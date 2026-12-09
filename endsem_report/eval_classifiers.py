import json,collections,sys
sys.path.insert(0,'.')
from oversight import features as F, classifier_v2 as C
sys.path.insert(0,'midsem_prototype')
from classifier import classify as v1
x=json.load(open('data/actions.json'))
m1={'R0':'easily','R1':'effort','R2':'effort','R3':'cannot','UNSURE':'unsure'}
cm=collections.Counter(); cm1=collections.Counter(); ask=collections.Counter(); ask1=collections.Counter()
for e in x:
    gt=e['ground_truth_reversible']
    v=C.classify_action(F.from_corpus(e))
    cm[(gt,v.label)]+=1; ask[(gt,v.ask)]+=1
    l1=m1[v1(e['command'])[0]]; cm1[(gt,l1)]+=1
    ask1[(gt, l1 in ('cannot','unsure'))]+=1
def show(name,cm):
    print(name); labs=['easily','effort','cannot','unsure']
    for g in ['easily','effort','cannot']:
        print(g, [cm[(g,l)] for l in labs])
    print('acc', sum(cm[(g,g)] for g in ['easily','effort','cannot'])/len(x))
show('fuzzy',cm); show('v1',cm1)
print('fuzzy ask',dict(ask)); print('v1 ask',dict(ask1))
print('src', collections.Counter((e['source'],e['ground_truth_reversible']) for e in x))
