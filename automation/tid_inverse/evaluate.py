"""Offline evaluation. The separate fifth cohort is never loaded by search."""
from collections import Counter
import json
from statistics import median

from .model import Model, public_model, snapshot, unique_mode
from .timing import BASE, Player, Timing, signed, page_jump


def metrics(errors):
    return dict(n=len(errors), exact=errors.count(0), within15=sum(abs(e)<=15 for e in errors),
                median_abs=median(map(abs, errors)) if errors else None, max_abs=max(map(abs,errors),default=None))


def supplement_holdout():
    """Allow the same-slot neutral control, remove its whole pair from learning."""
    data=snapshot("curves")
    records=public_model().records
    neutral={(x,n,l):v for x,n,l,w,a,b,v in records if (w,a,b)==(0,BASE,BASE)}
    errors=[]
    skipped=Counter()
    details=[]
    for x,n,l,w,a,b,actual in records:
        if (w,a,b)==(0,BASE,BASE):
            continue
        if (x,n,l) not in neutral:
            skipped["missing_control"]+=1
            continue
        train=Model({**data,"records":[r for r in records if r[:2]!=(x,n)]})
        dh,_=train.effect(x,n,"head",a,allow_prior=False)
        dt,_=train.effect(x,n,"tail",b,w,allow_prior=False)
        if dh is None or dt is None:
            skipped["missing_paired_delta"]+=1
            continue
        expected=(neutral[x,n,l]+dh+dt)%65536
        errors.append(signed(actual-expected))
        details.append([x,n,l,w,a,b,expected,actual])
    return dict(**metrics(errors),rejected=dict(skipped),eligible=len(errors)+sum(skipped.values()),rows=details)


def rectangle_holdout():
    """Predict neutral (x,y) from (x,b), (a,y), (a,b). No fitted curves.

    Collapse L only among training rows. Never reuse another L of the
    held-out x,y. No inaccessible targets in the accuracy denominator.
    """
    pairs={}
    for x,n,l,w,a,b,v in public_model().records:
        if (w,a,b)==(0,BASE,BASE):
            pairs.setdefault((x,x+n),[]).append((v-page_jump(n,0))%65536)
    reduced={p:unique_mode(Counter(vals)) for p,vals in pairs.items()}
    errors=[]
    used=0
    for (x,y),vals in pairs.items():
        predictions=Counter()
        for (a,b),v in reduced.items():
            if a==x or b==y or v is None:
                continue
            left=reduced.get((x,b))
            right=reduced.get((a,y))
            if left is not None and right is not None:
                predictions[(left+right-v)%65536]+=1
        predicted=unique_mode(predictions)
        if predicted is not None:
            used+=1
            errors.extend(signed(v-predicted) for v in vals)
    return dict(**metrics(errors),eligible=sum(map(len,pairs.values())),pairs=len(pairs),predicted_pairs=used)


def study():
    player=Player("A","male",reference=True)
    model=public_model()
    cohort=snapshot("cohort")
    assert not ({(r[0],r[1]) for r in model.records} & {(r[2],r[3]) for r in cohort})
    rows=[]
    for goal,seed,x,n,letter,a,b,v in cohort:
        mode=next(k for k,val in player.seeds.items() if val==int(seed,16))
        t=Timing(x,n,letter,mode,head=a,tail=b)
        t.validate(player)
        base=model.base(x,n,int(seed,16),"male",player.k,0,letter,curve_only=True)
        full=model.estimate(player,t)
        rows.append(dict(target=goal,seed=seed,f1=x,f2=n,L=letter,head=a,tail=b,
                         curve=base.value,predicted=full.value,actual=v,
                         residual=signed(v-full.value),components=full.components))
    return dict(curve_only=metrics([signed(r["actual"]-r["curve"]) for r in rows]),
                with_tables=metrics([r["residual"] for r in rows]),rows=rows)


def report():
    return dict(source_rows=len(public_model().records), controls=supplement_holdout(),
                neutral=rectangle_holdout(), fifth=study())


if __name__=="__main__":
    print(json.dumps(report(),indent=2))
