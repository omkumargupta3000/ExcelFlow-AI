"""Independent formula-oracle tests for bounded numerical goal seeking."""
from io import BytesIO
from unittest import TestCase, mock
from openpyxl import Workbook, load_workbook
from excelflow.engine import Engine
from excelflow.model import inspect_engine, RoleModel
from excelflow.web import calculate
from excelflow.demo import sample
from excelflow.goalseek import solve_goal, MAX_EVALUATIONS, MAX_PER_INPUT


def entry(w, **kwargs):
    e=Engine(w, **kwargs)
    return {"engine":e, "records":inspect_engine(e,RoleModel())}


class GoalSeekTests(TestCase):
    def solve(self,e,output,desired,inputs,overrides=None,requested=None):
        return solve_goal(e,e["records"],output,desired,inputs,overrides or {},calculate,requested)

    def test_transport_rounded_target_returns_verified_alternatives(self):
        w=load_workbook(BytesIO(sample("transport")),keep_links=False)
        e=entry(w)
        ids=["Scenario!B3","Scenario!B4","Scenario!B5","Scenario!B6","Scenario!B8"]
        result=self.solve(e,"Scenario!B12",60,ids)
        self.assertEqual(result["status"],"found")
        options={op["input"]:op for op in result["options"]}
        self.assertIn("Scenario!B4",options)
        self.assertIn("Scenario!B5",options)
        self.assertAlmostEqual(options["Scenario!B5"]["new"],191.075,delta=.03)
        self.assertAlmostEqual(options["Scenario!B4"]["new"],90/38.215,delta=.001)
        for op in result["options"]:
            self.assertEqual(op["actual"],60)
            self.assertEqual(len(op["overrides"]),1)
            actual=calculate(e,{"outputs":["Scenario!B12"],"overrides":op["overrides"]})[0]["value"]
            self.assertEqual(actual,60)
            self.assertGreater(op["new"],0)
        self.assertEqual(calculate(e,{"outputs":["Scenario!B12"],"overrides":{}})[0]["value"],39.79)
        self.assertLessEqual(result["evaluations"],MAX_EVALUATIONS)

    def test_exact_linear_with_existing_overrides_not_mutated(self):
        w=Workbook();s=w.active
        s["A1"]=10;s["A2"]=3;s["A3"]=999
        s["B1"]="=A1*A2";e=entry(w)
        overrides={"Sheet!A2":7}
        original=dict(overrides)
        result=self.solve(e,"Sheet!B1",91,["Sheet!A1","Sheet!A2","Sheet!A3"],overrides,"Sheet!A1")
        self.assertEqual(result["status"],"found")
        self.assertEqual(result["options"][0]["new"],13)
        self.assertEqual(result["options"][0]["actual"],91)
        self.assertEqual(overrides,original)
        self.assertEqual(result["eligible"],1)
        self.assertEqual(calculate(e,{"outputs":["Sheet!B1"],"overrides":overrides})[0]["value"],70)

    def test_discontinuity_cannot_be_reported_as_solution(self):
        w=Workbook();s=w.active;s["A1"]=10;s["B1"]="=IF(A1<15,0,100)";e=entry(w)
        result=self.solve(e,"Sheet!B1",50,["Sheet!A1"])
        self.assertEqual(result["status"],"not_found")
        self.assertEqual(result["options"],[])
        self.assertLessEqual(result["evaluations"],MAX_PER_INPUT+1)

    def test_excludes_unconfirmed_and_non_ancestor(self):
        w=Workbook();s=w.active;s["A1"]=10;s["A2"]=6;s["B1"]="=A1*3";e=entry(w)
        result=self.solve(e,"Sheet!B1",50,["Sheet!A2"])
        self.assertEqual(result["status"],"not_found")
        self.assertEqual(result["eligible"],0)
        with self.assertRaises(ValueError):
            self.solve(e,"Sheet!B1",50,["Sheet!A1","Sheet!A2"],requested="Sheet!A2")
        with self.assertRaises(ValueError):
            self.solve(e,"Sheet!B1",float("nan"),["Sheet!A1"])
        with self.assertRaises(ValueError):
            self.solve(e,"Sheet!A1",50,["Sheet!A1"])

    def test_negative_positive_and_zero_domain_bounds(self):
        w=Workbook();s=w.active;s["A1"]=5;s["A2"]=-5;s["A3"]=0
        s["B1"]="=A1*2";s["B2"]="=A2*2";s["B3"]="=A3*2";e=entry(w)
        positive=self.solve(e,"Sheet!B1",-6,["Sheet!A1"])
        self.assertEqual(positive["status"],"not_found")
        negative=self.solve(e,"Sheet!B2",-14,["Sheet!A2"])
        self.assertEqual(negative["status"],"found")
        self.assertAlmostEqual(negative["options"][0]["new"],-7)
        zero=self.solve(e,"Sheet!B3",22,["Sheet!A3"])
        self.assertEqual(zero["status"],"found")
        self.assertAlmostEqual(zero["options"][0]["new"],11)
        self.assertEqual(zero["options"][0]["range"],[0,1000])

    def test_current_already_meets_target(self):
        w=Workbook();s=w.active;s["A1"]=3;s["B1"]="=A1*2";e=entry(w)
        result=self.solve(e,"Sheet!B1",6,["Sheet!A1"])
        self.assertEqual(result["status"],"found")
        self.assertEqual(result["options"],[])
        self.assertEqual(result["evaluations"],1)

    def test_invalid_formula_and_linked_warning_block_search(self):
        w=Workbook();s=w.active;s["A1"]=0;s["B1"]="=10/A1";e=entry(w)
        self.assertEqual(self.solve(e,"Sheet!B1",10,["Sheet!A1"])["status"],"invalid")
        w=Workbook();s=w.active;s["A1"]=2;s["B1"]="=A1*SUM('[Rates.xlsx]Sheet'!A1:A2)"
        linked=Workbook();linked.active["A1"]=5
        e=entry(w,companions={"Rates.xlsx":linked})
        result=self.solve(e,"Sheet!B1",20,["Sheet!A1"])
        self.assertEqual(result["status"],"invalid")
        self.assertEqual(result["options"],[])

    def test_respects_global_evaluation_budget(self):
        w=Workbook();s=w.active
        for i in range(1,12):s.cell(i,1,10)
        s["B1"]="=SUM(A1:A11)"
        e=entry(w)
        with mock.patch("excelflow.goalseek.MAX_EVALUATIONS",5):
            result=self.solve(e,"Sheet!B1",999,[f"Sheet!A{i}" for i in range(1,12)])
        self.assertTrue(result["budgetExhausted"])
        self.assertLessEqual(result["evaluations"],5)
