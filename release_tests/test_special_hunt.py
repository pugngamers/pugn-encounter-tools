import sys
from pathlib import Path
from types import SimpleNamespace as NS
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"app"))
from special_hunt import Target,decision,fish_species,GIFT_SPECIES,MODES,egg_result

class SpecialTests(unittest.TestCase):
    def setUp(self):
        self.species=NS(index=150,abilities=[NS(name="Pressure")])
        self.fields=dict(nature="Timid",ability="Pressure",gender="Genderless",
                         minimum="1,2,3,4,5,6",maximum="31,31,31,31,31,31",min_total="21")
        self.target=Target.make(self.species,self.fields,True)
        self.mon=NS(is_valid=True,is_egg=False,is_shiny=True,species=self.species,
                    nature=NS(name="Timid"),ability=NS(name="Pressure"),gender=None,
                    ivs=NS(hp=1,attack=2,defence=3,special_attack=4,special_defence=5,speed=6))
    def test_match_and_protect_shiny(self):
        self.assertEqual(decision(self.target,self.mon),"match")
        self.assertEqual(decision(self.target,self.mon,True),"review")
        self.mon.ivs.special_attack=3
        self.assertEqual(decision(self.target,self.mon),"review")
        self.mon.is_shiny=False
        self.assertEqual(decision(self.target,self.mon),"reject")
    def test_nonshiny_and_invalid(self):
        t=Target.make(self.species,self.fields,False)
        self.mon.is_shiny=False
        self.assertEqual(decision(t,self.mon),"match")
        self.mon.is_egg=True
        self.assertEqual(decision(t,self.mon),"review")
        self.mon.is_egg=False;self.mon.is_valid=False
        self.assertEqual(decision(t,self.mon),"review")
    def test_bounds_and_nature(self):
        with self.assertRaises(ValueError):Target.make(self.species,{**self.fields,"minimum":"32,0,0,0,0,0"},True)
        with self.assertRaises(ValueError):Target.make(self.species,{**self.fields,"ability":"Static"},True)
        self.mon.nature.name="Hardy"
        self.assertEqual(decision(self.target,self.mon),"review")
    def test_rod_and_gift(self):
        table=NS(fishing_encounter_rate=1,old_rod_encounters=[NS(species=NS(name="Magikarp"),encounter_rate=70)],good_rod_encounters=[NS(species=NS(name="Poliwag"),encounter_rate=40)])
        self.assertEqual(fish_species(table,"Old Rod"),("Magikarp",))
        self.assertEqual(fish_species(table,"Good Rod"),("Poliwag",))
        self.assertEqual(fish_species(None,"Old Rod"),())
        self.assertNotIn("Togepi",GIFT_SPECIES)
        self.assertEqual(len(set(MODES.values())),5)

    def test_egg_policy(self):
        self.assertEqual(egg_result(self.target,self.mon),"match")
        self.mon.is_shiny=False
        self.assertEqual(egg_result(self.target,self.mon),"review")
        self.assertEqual(egg_result(self.target,self.mon,repeatable=True),"reject")
        self.mon.is_shiny=True
        self.assertEqual(egg_result(self.target,self.mon,blocked=True),"review")
        self.mon.is_egg=True
        self.assertEqual(egg_result(self.target,self.mon,repeatable=True),"review")
        self.mon.is_egg=False;self.mon.species=NS(index=25)
        self.assertEqual(egg_result(self.target,self.mon,repeatable=True),"review")

if __name__=="__main__":unittest.main()
