"""Small analytically solved cases for the new loop/tag adapter."""
import unittest
from single_loop_bound import evaluate_loop

def ins(pc,asm,wait=0,wrbar=7,rdbar=7,stall=1):
    return dict(pc=pc,asm=asm,wait=wait,wrbar=wrbar,rdbar=rdbar,stall=stall)

class SingleLoopTests(unittest.TestCase):
    def test_load_result_and_encoded_return(self):
        path=[ins(0,'LDL.64 R0, [R2]',wrbar=0),ins(16,'USE R0',wait=1)]
        r=evaluate_loop(path,lambda i,k:4 if k=='wrbar' else 0)
        self.assertEqual(r['cycles'],5)

    def test_read_release_is_distinct_from_result(self):
        path=[ins(0,'UTMALDG dummy',rdbar=0),ins(16,'OVERWRITE',wait=1)]
        r=evaluate_loop(path,lambda i,k:15 if k=='rdbar' else 99)
        self.assertEqual(r['cycles'],16)

    def test_previous_iteration_setter(self):
        path=[ins(0,'USE',wait=1),ins(16,'INDEPENDENT'),ins(32,'LDL.64 R0, [R2]',wrbar=0)]
        r=evaluate_loop(path,lambda i,k:4)
        self.assertEqual(r['cycles'],6)
        self.assertTrue(any(e['src']=='0x20' and e['dst']=='0x0' and e['lag']==1 for e in r['added_edges']))

if __name__=='__main__':unittest.main()
