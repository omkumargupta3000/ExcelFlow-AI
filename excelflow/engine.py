"""Excel formula parser and sandboxed evaluator. No Python eval, macros or external I/O."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from math import ceil, floor, isfinite, sqrt
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from collections import defaultdict
import re

from openpyxl.formula import Tokenizer
from openpyxl.utils.cell import range_boundaries, get_column_letter
from openpyxl.utils.datetime import to_excel

MAX_RANGE = 12000
MAX_FORMULA = 8000
MAX_EVAL_NODES = 100000

class FormulaError(Exception):
    def __init__(self, code, message=None):
        self.code = code
        self.message = message or code
        super().__init__(self.message)

@dataclass
class Range:
    rows: list
    def flat(self):
        return [x for row in self.rows for x in row]

class Parser:
    """Pratt parser for the supported Excel expression subset."""
    BP = {"=":10,"<>":10,"<":10,">":10,"<=":10,">=":10,"&":20,
          "+":30,"-":30,"*":40,"/":40,"^":50}
    def __init__(self, formula):
        if len(formula)>MAX_FORMULA:
            raise FormulaError("#LIMIT!", "Formula exceeds length limit")
        try: self.tokens = [t for t in Tokenizer(formula).items if t.type != "WHITE-SPACE"]
        except Exception as exc: raise FormulaError("#UNSUPPORTED!",str(exc)) from exc
        self.i=0
    def peek(self):
        return self.tokens[self.i] if self.i<len(self.tokens) else None
    def pop(self):
        t=self.peek()
        if t is None: raise FormulaError("#VALUE!","Unexpected end of formula")
        self.i+=1
        return t
    def parse(self):
        node=self.expr(0)
        if self.peek(): raise FormulaError("#UNSUPPORTED!","Unexpected token: "+self.peek().value)
        return node
    def expr(self,min_bp=0):
        t=self.pop()
        if t.type=="OPERATOR-PREFIX" and t.value in ("+","-"):
            left=("unary",t.value,self.expr(60))
        elif t.type=="PAREN" and t.subtype=="OPEN":
            left=self.expr()
            q=self.pop()
            if q.type!="PAREN" or q.subtype!="CLOSE": raise FormulaError("#VALUE!","Unmatched parenthesis")
        elif t.type=="FUNC" and t.subtype=="OPEN":
            name=t.value[:-1].upper().removeprefix("_XLFN.").removeprefix("_XLWS.")
            args=[]
            while True:
                q=self.peek()
                if not q: raise FormulaError("#VALUE!","Unclosed function")
                if q.type=="FUNC" and q.subtype=="CLOSE":
                    if args and self.tokens[self.i-1].type=="SEP": args.append(("val",None))
                    self.pop();break
                if q.type=="SEP" and q.subtype=="ARG": args.append(("val",None));self.pop();continue
                args.append(self.expr())
                q=self.peek()
                if q and q.type=="SEP" and q.subtype=="ARG": self.pop();continue
                if q and q.type=="FUNC" and q.subtype=="CLOSE": self.pop();break
                raise FormulaError("#VALUE!","Invalid function arguments")
            left=("func",name,args)
        elif t.type=="OPERAND":
            if t.subtype=="RANGE": left=("ref",t.value)
            elif t.subtype=="NUMBER": left=("val",float(t.value))
            elif t.subtype=="TEXT": left=("val",t.value[1:-1].replace('""','"'))
            elif t.subtype=="LOGICAL": left=("val",t.value.upper()=="TRUE")
            elif t.subtype=="ERROR": left=("error",t.value)
            else: raise FormulaError("#UNSUPPORTED!","Unsupported operand "+t.value)
        else: raise FormulaError("#UNSUPPORTED!","Unsupported token "+t.value)
        while True:
            t=self.peek()
            if not t: break
            if t.type=="OPERATOR-POSTFIX" and t.value=="%" and 70>=min_bp:
                self.pop();left=("post",left);continue
            if t.type!="OPERATOR-INFIX" or t.value not in self.BP or self.BP[t.value]<min_bp: break
            self.pop()
            left=("bin",t.value,left,self.expr(self.BP[t.value]+1))
        return left

def refs(node):
    typ=node[0]
    if typ=="ref": yield node[1]
    elif typ=="func":
        for a in node[2]: yield from refs(a)
    elif typ=="bin":
        yield from refs(node[2]);yield from refs(node[3])
    elif typ=="unary": yield from refs(node[2])
    elif typ=="post": yield from refs(node[1])

def scalar(value):
    if isinstance(value,Range):
        if len(value.rows)==1 and len(value.rows[0])==1: return value.rows[0][0]
        raise FormulaError("#VALUE!","Array result needs an aggregation")
    return value

def flatten(items):
    return [x for v in items for x in (v.flat() if isinstance(v,Range) else [v])]

def num(v):
    v=scalar(v)
    if v is None or v=="": return 0
    if isinstance(v,(date,datetime)): return to_excel(v)
    if isinstance(v,(int,float)): return v
    try: return float(v)
    except (ValueError,TypeError): raise FormulaError("#VALUE!","Expected number")

def truth(v):
    v=scalar(v)
    if isinstance(v,str):
        if v.upper() in ("TRUE","FALSE"): return v.upper()=="TRUE"
        raise FormulaError("#VALUE!","Expected logical value")
    return bool(v)

def fmt(v):
    v=scalar(v)
    if v is None:return ""
    if isinstance(v,bool):return "TRUE" if v else "FALSE"
    if isinstance(v,float) and v.is_integer():return str(int(v))
    return str(v)

def compare(a,b,op):
    a,b=scalar(a),scalar(b)
    if a is None:a="" if isinstance(b,str) else 0
    if b is None:b="" if isinstance(a,str) else 0
    if isinstance(a,str) and isinstance(b,str):a,b=a.casefold(),b.casefold()
    elif isinstance(a,(int,float)) and isinstance(b,(int,float)):pass
    elif type(a)!=type(b):a,b=(isinstance(a,str),str(a)),(isinstance(b,str),str(b))
    try:
        return {"=":lambda:a==b,"<>":lambda:a!=b,"<":lambda:a<b,">":lambda:a>b,"<=":lambda:a<=b,">=":lambda:a>=b}[op]()
    except TypeError:raise FormulaError("#VALUE!","Incompatible operands")

def criteria_match(v,criteria):
    criteria=scalar(criteria)
    if not isinstance(criteria,str):return compare(v,criteria,"=")
    m=re.match(r"^(<=|>=|<>|=|<|>)(.*)$",criteria)
    op,rhs=(m.group(1),m.group(2)) if m else ("=",criteria)
    if re.search(r"(?<!~)[*?]",rhs):
        pat="";i=0
        while i<len(rhs):
            ch=rhs[i]
            if ch=="~" and i+1<len(rhs):i+=1;pat+=re.escape(rhs[i])
            elif ch=="*":pat+=".*"
            elif ch=="?":pat+="."
            else:pat+=re.escape(ch)
            i+=1
        match=bool(re.fullmatch(pat,fmt(v),re.IGNORECASE))
        if op in ("=","<>"):return match if op=="=" else not match
    try:
        rhs=float(rhs)
        if isinstance(v,str):v=float(v)
    except (ValueError,TypeError):pass
    return compare(v,rhs,op)

def as_range(v): return v if isinstance(v,Range) else Range([[v]])

def round_excel(v,d=0):
    d=int(num(d))
    if abs(d)>100: raise FormulaError("#NUM!","Unsupported rounding precision")
    try:return float(Decimal(str(num(v))).quantize(Decimal("1").scaleb(-d),rounding=ROUND_HALF_UP))
    except Exception:raise FormulaError("#NUM!","Invalid round")

class Engine:
    def __init__(self,workbook):
        self.wb=workbook
        self.cells={}
        self.sheetmap={s.title.casefold():s.title for s in workbook.worksheets}
        self.ast={}
        self.errors={}
        self.deps={}
        self.rev=defaultdict(set)
        for sheet in workbook.worksheets:
            for cell in sheet._cells.values():
                if cell.value is not None:
                    self.cells[(sheet.title,cell.coordinate)]=cell
        for key,cell in self.cells.items():
            if cell.data_type!="f":continue
            try:
                if not isinstance(cell.value,str):raise FormulaError("#UNSUPPORTED!","Array or data-table formula")
                tree=Parser(cell.value).parse()
                self.ast[key]=tree
                found=set()
                for ref in refs(tree):found.update(self.resolve_ref(key[0],ref)[0])
                self.deps[key]=found
                for d in found:self.rev[d].add(key)
            except (FormulaError,ValueError,RecursionError) as exc:
                self.errors[key]=exc if isinstance(exc,FormulaError) else FormulaError("#UNSUPPORTED!",str(exc))
    def resolve_ref(self,current,raw,visited=None):
        if "[" in raw or "]" in raw or "#" in raw:
            raise FormulaError("#UNSUPPORTED!","External, structured or spilled reference")
        if "!" in raw:
            sh,addr=raw.rsplit("!",1)
            sh=sh.strip("'").replace("''","'")
            if sh.casefold() not in self.sheetmap:raise FormulaError("#REF!","Missing worksheet")
            sh=self.sheetmap[sh.casefold()]
        else:sh,addr=current,raw
        addr=addr.replace("$","")
        if not re.fullmatch(r"[A-Za-z]{1,3}[1-9][0-9]*(?::[A-Za-z]{1,3}[1-9][0-9]*)?",addr):
            try:
                name=self.wb[sh].defined_names.get(addr) or self.wb.defined_names.get(addr)
                if not name:raise ValueError()
                destinations=list(name.destinations)
                if len(destinations)!=1:raise ValueError()
                sheet,target=destinations[0]
                if addr in (visited or set()):raise ValueError()
                safe_sheet="'"+sheet.replace("'","''")+"'"
                return self.resolve_ref(sh,safe_sheet+"!"+target,(visited or set())|{addr})
            except Exception:raise FormulaError("#UNSUPPORTED!","Unknown or non-cell named reference: "+raw)
        c1,r1,c2,r2=range_boundaries(addr)
        r1,r2=sorted((r1,r2));c1,c2=sorted((c1,c2))
        if c2>16384 or r2>1048576 or (r2-r1+1)*(c2-c1+1)>MAX_RANGE:
            raise FormulaError("#LIMIT!","Range is too large")
        keys=[(sh,get_column_letter(c)+str(r)) for r in range(r1,r2+1) for c in range(c1,c2+1)]
        return keys,(r2-r1+1,c2-c1+1),":" in addr
    def calculate(self,overrides=None):
        return Evaluation(self,overrides or {})

class Evaluation:
    def __init__(self,engine,overrides):
        self.engine=engine;self.overrides=overrides;self.cache={};self.stack=set();self.steps=0
    def cell(self,key):
        self.steps+=1
        if self.steps>MAX_EVAL_NODES:raise FormulaError("#LIMIT!","Calculation complexity limit")
        if key in self.overrides:return self.overrides[key]
        if key in self.cache:
            v=self.cache[key]
            if isinstance(v,FormulaError):raise v
            return v
        if key in self.stack:raise FormulaError("#CYCLE!","Circular dependency")
        if key in self.engine.errors:raise self.engine.errors[key]
        cell=self.engine.cells.get(key)
        if cell is None:return None
        if cell.data_type=="e":raise FormulaError(cell.value)
        if cell.data_type!="f":return cell.value
        self.stack.add(key)
        try:
            val=scalar(self.evaluate(self.engine.ast[key],key[0]))
            if isinstance(val,(float,int)) and not isinstance(val,bool) and not isfinite(val):raise FormulaError("#NUM!")
            self.cache[key]=val
            return val
        except FormulaError as exc:
            self.cache[key]=exc;raise
        except (ArithmeticError,ValueError,TypeError,IndexError,OverflowError,RecursionError) as exc:
            err=FormulaError("#VALUE!",str(exc));self.cache[key]=err;raise err from exc
        finally:self.stack.remove(key)
    def evaluate(self,n,sheet):
        typ=n[0]
        if typ=="val":return n[1]
        if typ=="error":raise FormulaError(n[1])
        if typ=="ref":
            keys,shape,explicit=self.engine.resolve_ref(sheet,n[1])
            if not explicit and len(keys)==1:return self.cell(keys[0])
            vals=[self.cell(k) for k in keys]
            return Range([vals[i:i+shape[1]] for i in range(0,len(vals),shape[1])])
        if typ=="unary":
            v=scalar(self.evaluate(n[2],sheet))
            return v if n[1]=="+" else -num(v)
        if typ=="post":return num(self.evaluate(n[1],sheet))/100
        if typ=="bin":
            op=n[1];a,b=self.evaluate(n[2],sheet),self.evaluate(n[3],sheet)
            if op in ("=","<>","<",">","<=",">="):return compare(a,b,op)
            if op=="&":return fmt(a)+fmt(b)
            a,b=num(a),num(b)
            if op=="+":return a+b
            if op=="-":return a-b
            if op=="*":return a*b
            if op=="/":
                if b==0:raise FormulaError("#DIV/0!")
                return a/b
            if op=="^":
                try:
                    v=a**b
                    if isinstance(v,complex):raise ValueError()
                    return v
                except (ArithmeticError,ValueError):raise FormulaError("#NUM!")
        if typ=="func":return self.function(n[1],n[2],sheet)
        raise FormulaError("#UNSUPPORTED!")
    def function(self,name,args,sheet):
        def ev(i):
            if i>=len(args):return None
            return self.evaluate(args[i],sheet)
        if name=="IF":
            if not 2<=len(args)<=3:raise FormulaError("#VALUE!","IF expects two or three arguments")
            return ev(1) if truth(ev(0)) else (ev(2) if len(args)>2 else False)
        if name=="IFERROR":
            try:return ev(0)
            except FormulaError as exc:
                if exc.code in ("#UNSUPPORTED!","#LIMIT!","#CYCLE!"):raise
                return ev(1)
        if name=="IFNA":
            try:return ev(0)
            except FormulaError as exc:
                if exc.code!="#N/A":raise
                return ev(1)
        if name=="IFS":
            if len(args)%2:raise FormulaError("#VALUE!")
            for i in range(0,len(args),2):
                if truth(ev(i)):return ev(i+1)
            raise FormulaError("#N/A")
        a=[self.evaluate(x,sheet) for x in args]
        f=flatten(a)
        nums=[x for x in f if isinstance(x,(int,float)) and not isinstance(x,bool)]
        if name in ("SUM","AVERAGE","MIN","MAX","MEDIAN","COUNT","COUNTA","PRODUCT"):
            if name=="SUM":return sum(nums)
            if name=="COUNT":return len(nums)
            if name=="COUNTA":return sum(x is not None for x in f)
            if name=="AVERAGE":
                if not nums:raise FormulaError("#DIV/0!")
                return sum(nums)/len(nums)
            if name=="MIN":return min(nums,default=0)
            if name=="MAX":return max(nums,default=0)
            if name=="MEDIAN":
                if not nums:raise FormulaError("#NUM!")
                return median(nums)
            result=1
            for x in nums:result*=x
            return result if nums else 0
        if name=="SUMPRODUCT":
            arrays=[as_range(x).flat() for x in a]
            if not arrays or len({len(x) for x in arrays})!=1:raise FormulaError("#VALUE!")
            total=0
            for row in zip(*arrays):
                product=1
                for v in row:product*=v if isinstance(v,(int,float)) else 0
                total+=product
            return total
        if name in ("AND","OR"):return (all if name=="AND" else any)(truth(x) for x in f)
        if name=="NOT":return not truth(a[0])
        if name=="ABS":return abs(num(a[0]))
        if name=="ROUND":return round_excel(a[0],a[1])
        if name in ("ROUNDUP","ROUNDDOWN"):
            x,d=num(a[0]),int(num(a[1]))
            if abs(d)>100:raise FormulaError("#NUM!")
            k=10**d;sign=1 if x>=0 else -1
            return sign*(ceil(abs(x)*k) if name=="ROUNDUP" else floor(abs(x)*k))/k
        if name=="INT":return floor(num(a[0]))
        if name=="TRUNC":
            x,d=num(a[0]),int(num(a[1])) if len(a)>1 else 0
            if abs(d)>100:raise FormulaError("#NUM!")
            k=10**d;return (floor(x*k) if x>=0 else ceil(x*k))/k
        if name=="MOD":
            x,y=num(a[0]),num(a[1])
            if y==0:raise FormulaError("#DIV/0!")
            return x%y
        if name=="SQRT":
            if num(a[0])<0:raise FormulaError("#NUM!")
            return sqrt(num(a[0]))
        if name=="POWER":return num(a[0])**num(a[1])
        if name=="LEN":return len(fmt(a[0]))
        if name=="LOWER":return fmt(a[0]).lower()
        if name=="UPPER":return fmt(a[0]).upper()
        if name=="TRIM":return " ".join(fmt(a[0]).split())
        if name in ("CONCAT","CONCATENATE"):return "".join(fmt(x) for x in f)
        if name in ("LEFT","RIGHT"):
            s,k=fmt(a[0]),int(num(a[1])) if len(a)>1 else 1
            if k<0:raise FormulaError("#VALUE!")
            return s[:k] if name=="LEFT" else (s[-k:] if k else "")
        if name=="MID":
            s,start,k=fmt(a[0]),int(num(a[1])),int(num(a[2]))
            if start<1 or k<0:raise FormulaError("#VALUE!")
            return s[start-1:start-1+k]
        if name in ("ISNUMBER","ISTEXT","ISBLANK"):
            v=scalar(a[0]);return (isinstance(v,(int,float)) and not isinstance(v,bool)) if name=="ISNUMBER" else isinstance(v,str) if name=="ISTEXT" else v is None
        if name in ("SUMIF","COUNTIF","AVERAGEIF","SUMIFS","COUNTIFS","AVERAGEIFS"):
            multi=name.endswith("IFS")
            prefix=name.removesuffix("IFS").removesuffix("IF")
            if multi:
                if prefix=="COUNT":check=a;vals=as_range(a[0]).flat()
                else:vals=as_range(a[0]).flat();check=a[1:]
            else:
                check=a[:2]
                vals=as_range(a[2] if len(a)>2 and prefix!="COUNT" else a[0]).flat()
            if not check or len(check)%2:raise FormulaError("#VALUE!")
            ranges=[(as_range(check[i]).flat(),check[i+1]) for i in range(0,len(check),2)]
            if any(len(r)!=len(vals) for r,c in ranges):raise FormulaError("#VALUE!","Criteria ranges must match")
            chosen=[v for i,v in enumerate(vals) if all(criteria_match(r[i],c) for r,c in ranges)]
            if prefix=="COUNT":return len(chosen)
            nv=[v for v in chosen if isinstance(v,(int,float)) and not isinstance(v,bool)]
            if prefix=="AVERAGE":
                if not nv:raise FormulaError("#DIV/0!")
                return sum(nv)/len(nv)
            return sum(nv)
        if name=="INDEX":
            arr=as_range(a[0]).rows
            row=int(num(a[1]));col=int(num(a[2])) if len(a)>2 else 1
            if row<1 or col<1 or row>len(arr) or col>len(arr[0]):raise FormulaError("#REF!")
            return arr[row-1][col-1]
        if name=="MATCH":
            if len(a)<3 or num(a[2])!=0:raise FormulaError("#UNSUPPORTED!","MATCH supports exact match (0)")
            for i,v in enumerate(as_range(a[1]).flat(),1):
                if compare(v,a[0],"="):return i
            raise FormulaError("#N/A")
        if name in ("VLOOKUP","HLOOKUP"):
            if len(a)<4 or truth(a[3]):raise FormulaError("#UNSUPPORTED!","Lookup requires explicit exact-match FALSE")
            rows=as_range(a[1]).rows
            if name=="HLOOKUP":rows=[list(r) for r in zip(*rows)]
            ix=int(num(a[2]))
            if ix<1 or ix>len(rows[0]):raise FormulaError("#REF!")
            for row in rows:
                if compare(row[0],a[0],"="):return row[ix-1]
            raise FormulaError("#N/A")
        if name=="XLOOKUP":
            if len(a)>4 and num(a[4])!=0:raise FormulaError("#UNSUPPORTED!","XLOOKUP exact match only")
            if len(a)>5 and num(a[5])!=1:raise FormulaError("#UNSUPPORTED!","XLOOKUP first-to-last only")
            xs,ys=as_range(a[1]).flat(),as_range(a[2]).flat()
            if len(xs)!=len(ys):raise FormulaError("#VALUE!")
            for x,y in zip(xs,ys):
                if compare(x,a[0],"="):return y
            if len(a)>3:return scalar(a[3])
            raise FormulaError("#N/A")
        if name=="PMT":
            rate,n,pv=num(a[0]),num(a[1]),num(a[2]);fv=num(a[3]) if len(a)>3 else 0;t=num(a[4]) if len(a)>4 else 0
            if n==0:raise FormulaError("#DIV/0!")
            if rate==0:return -(pv+fv)/n
            v=(1+rate)**n
            return -rate*(pv*v+fv)/((1+rate*t)*(v-1))
        if name=="NPV":
            rate=num(a[0]);cash=[x for x in flatten(a[1:]) if isinstance(x,(int,float)) and not isinstance(x,bool)]
            return sum(x/(1+rate)**i for i,x in enumerate(cash,1))
        raise FormulaError("#UNSUPPORTED!","Function not implemented: "+name)
