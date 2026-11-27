"""Check the cycle algorithm against exhaustive small-graph enumeration."""
from fractions import Fraction
import random
import unittest
from pipeline_cycle_bound import Edge, collapse_zero_lag, maximum_cycle_mean


def exhaustive_mean(nodes, edges):
    outgoing = {n: [] for n in nodes}
    for e in edges:
        outgoing[e['src']].append(e)
    best = Fraction(-1)
    def walk(start, at, visited, total, count):
        nonlocal best
        for e in outgoing[at]:
            if e['dst'] == start:
                best = max(best, Fraction(total + e['cycles'], count + 1))
            elif e['dst'] not in visited:
                walk(start, e['dst'], visited | {e['dst']},
                     total + e['cycles'], count + 1)
    for n in nodes:
        walk(n, n, {n}, 0, 0)
    return best


class CycleProofTests(unittest.TestCase):
    def test_two_iteration_feedback(self):
        nodes=['a','b']
        edges=[dict(src='a',dst='b',cycles=900),dict(src='b',dst='a',cycles=500)]
        mean,certificate=maximum_cycle_mean(nodes,edges)
        self.assertEqual(mean,700)
        self.assertEqual(sum(e['cycles'] for e in certificate),1400)
        self.assertEqual(len(certificate),2)

    def test_zero_lag_chain_is_not_an_extra_iteration(self):
        nodes=['a','b','c']
        edges=[Edge('a','b',0,300,'first'),Edge('b','c',0,400,'second'),
               Edge('c','a',1,100,'next tile')]
        boundaries,compressed=collapse_zero_lag(nodes,edges)
        self.assertEqual(maximum_cycle_mean(boundaries,compressed)[0],800)

    def test_random_graphs_against_exhaustive_cycles(self):
        rng=random.Random(841)
        for trial in range(100):
            nodes=[str(i) for i in range(2+trial%4)]
            edges=[dict(src=n,dst=n,cycles=0) for n in nodes]
            for a in nodes:
                for b in nodes:
                    if rng.random()<0.45:
                        edges.append(dict(src=a,dst=b,cycles=rng.randrange(31)))
            with self.subTest(trial=trial):
                self.assertEqual(maximum_cycle_mean(nodes,edges)[0],exhaustive_mean(nodes,edges))

    def test_invalid_same_iteration_cycle_rejected(self):
        with self.assertRaisesRegex(AssertionError,'Zero-lag'):
            collapse_zero_lag(['a','b'],[Edge('a','b',0,1,'x'),Edge('b','a',0,1,'x')])


if __name__=='__main__':
    unittest.main()
