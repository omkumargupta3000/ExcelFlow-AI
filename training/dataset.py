"""Original synthetic examples with explicit cell-role labels independent of classifier features."""
from random import Random
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Protection
from openpyxl.utils import get_column_letter

FAMILIES=[
 ('Delivery','Route distance','Vehicle mileage','Diesel rate','Fixed insurance','Fuel consumption cost','Operating estimate','Cost per distance'),
 ('Wholesale','Quantity','Selling price','Procurement cost','Fixed overhead','Gross revenue','Net profit','Unit margin'),
 ('Manufacturing','Units to produce','Material price','Hours per unit','Statutory burden','Direct material','Total production cost','Unit cost'),
 ('Energy','Usage kWh','Unit tariff','Operating hours','Fixed grid charge','Energy cost','Total bill','Cost per hour'),
 ('Student event','Ticket quantity','Ticket price','Cost per guest','Fixed venue fee','Gross receipts','Event profit','Profit per ticket'),
 ('Logistics','Parcels','Price per parcel','Cost per parcel','Fixed depot rent','Parcel revenue','Total contribution','Margin per parcel'),
 ('Business finance','Monthly volume','Service rate','Variable cost','Fixed platform fee','Gross receipts','Net earnings','Earnings per unit'),
 ('Construction','Material units','Unit price','Labour amount','Fixed permit fee','Material expense','Project estimate','Cost per unit'),
 ('Subscription','Customers','Monthly price','Service cost','Fixed platform charge','Monthly revenue','Net contribution','Contribution per customer'),
 ('Facilities','Floor area','Unit cleaning rate','Staff cost','Fixed equipment lease','Cleaning budget','Final monthly estimate','Cost per area'),
 ('Education','Enrolment','Course fee','Printed material','Fixed admin fee','Tuition revenue','Final surplus','Surplus per learner'),
 ('Agriculture','Cultivated area','Input unit price','Labour hours','Fixed land charge','Input expenditure','Total estimate','Estimate per area')
]

def make_workbook(family,seed):
    rng=Random(seed);w=Workbook();s=w.active;s.title='Input model' if rng.random()<.5 else 'Plan'
    title,*names=FAMILIES[family]; label_col=rng.randint(1,4);val_col=label_col+1 if rng.random()<.8 else label_col+2
    row0=rng.randint(2,7);letter=get_column_letter(val_col);aux=get_column_letter(val_col+2)
    labels={}
    def mark(ws,cell,role):labels[(ws.title,cell.coordinate)]=role
    def cell(row, col, value, role):
        c=s.cell(row,col,value);mark(s,c,role)
        if role=='label':c.font=Font(bold=rng.random()<.4)
        else:
            if rng.random()<.75 and role=='input':c.fill=PatternFill('solid',fgColor=rng.choice(['DCEEE0','FFE3AE','E2E8F1']))
            if rng.random()<.45 and role=='constant':c.fill=PatternFill('solid',fgColor='F0E8DA')
            if rng.random()<.7 and role=='output':c.font=Font(bold=True)
            if role=='input' and rng.random()<.7:c.protection=Protection(locked=False)
            if rng.random()<.35 and role in ('input','constant','output','intermediate'):c.number_format='#,##0.00'
        return c
    cell(1,label_col,title+' worksheet','label')
    cell(row0,label_col,'Assumptions and working','label')
    for i in range(4):
        name=names[i]
        if rng.random()<.12:name=rng.choice(['Variable A','Value','Parameter','Entered amount','Assumption'])
        cell(row0+i+1,label_col,name,'label')
        val=round(rng.uniform(3,500),2)
        cell(row0+i+1,val_col,val,'input' if i<3 else 'constant')
    ref=lambda i:letter+str(row0+i+1)
    for i in [4,5,6]:
        cell(row0+i+1,label_col,names[i],'label')
        formula=[f'={ref(0)}*{ref(1)}',f'={ref(4)}+IF({ref(2)}>0,{ref(2)},0)+{ref(3)}',f'=ROUND({ref(5)}/{ref(0)},2)'][i-4]
        cell(row0+i+1,val_col,formula,'output' if i==6 else 'intermediate')
    # Extra branch and style/literal variety: some sheets contain unreferenced inputs or a second KPI.
    if rng.random()<.8:
        cell(row0+8,label_col,rng.choice(['Final amount','Summary total','Net balance','Key result']),'label')
        cell(row0+8,val_col,'='+ref(5)+'*1.05','output')
    cell(row0+9,label_col,'Fixed coefficient','label');cell(row0+9,val_col,0.05,'constant')
    cell(row0+11,label_col,'Billable?','label');cell(row0+11,val_col,True,'input')
    cell(row0+12,label_col,'Adjusted total','label');cell(row0+12,val_col,'=IF('+letter+str(row0+11)+','+ref(6)+',0)','output')
    if rng.random()<.6:
        t=w.create_sheet('Summary')
        c=t.cell(2,1,'Final workbook result');mark(t,c,'label')
        c=t.cell(2,2,"='"+s.title+"'!"+ref(6));mark(t,c,'output')
        c.font=Font(bold=True)
    if rng.random()<.6:
        cell(row0+13,label_col,'Input category','label');cell(row0+13,val_col,'Standard','input')
        cell(row0+14,label_col,'Category charge','label');cell(row0+14,val_col,'=IF('+letter+str(row0+13)+'="Standard",'+ref(2)+',0)','output')
    return w,labels

def split_examples():
    # Whole workbook families are held out: no cells from families 9–11 in training.
    train=[make_workbook(f,1000+f*100+i) for f in range(9) for i in range(12)]
    test=[make_workbook(f,9000+f*100+i) for f in range(9,12) for i in range(8)]
    return train,test
