#!/usr/bin/env python
"""Field and gradient ranges over Z and ttbar, one workbook per beam.

Reads the CSV tables of generate_catalogue.py for both energies and both beams:

    for c in z t; do for b in 1 2; do python generate_catalogue.py -c $c -b $b; done; done
    python tools/strength_ranges.py

Sheet "Flat" has one row per position, Z and ttbar matched by magnet type,
length and position. Sheet "By type" has the range of the absolute value for
each type code and length. An element absent at one energy reads "None".
The sextupole gradient is B''/2 = k2*Brho/2, as in the catalogue.
"""
import argparse, bisect, collections, csv, re
from pathlib import Path
import openpyxl
from openpyxl.styles import Font,PatternFill,Alignment
from openpyxl.utils import get_column_letter

ROOT=Path(__file__).resolve().parents[1]
ap=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--tables",type=Path,default=ROOT/"acc-models-fcc-ee"/"magnet_catalogue",help="holds <z|t>/magnets_*.csv")
ap.add_argument("--output",type=Path,default=Path("."),help="folder for the workbooks")
args=ap.parse_args()

# ---------- reading and matching the two energies
def rd(kind,c,b):
    return list(csv.DictReader(l for l in open(args.tables/c/f"{kind}_{c}_beam_{b}.csv") if not l.startswith("#")))
def load(c,b):
    out=[]
    for r in rd("magnets",c,b): r["_k"]=r["element_type"]; out.append(r)
    for r in rd("multipoles",c,b): r["_k"]="Thin "+r["multipole_type"]; out.append(r)
    return out
def match(b,tol=1.0):
    Z=load("z",b); T=load("t",b); used=set()
    by=collections.defaultdict(list)
    for i,t in enumerate(T): by[t["_k"]].append((float(t["s"]),i))
    for v in by.values(): v.sort()
    pairs=[]
    for z in Z:
        v=by[z["_k"]]; s=float(z["s"]); j=bisect.bisect_left(v,(s-tol,-1)); best=None
        while j<len(v) and v[j][0]<=s+tol:
            i=v[j][1]
            if i not in used and abs(float(T[i]["length"])-float(z["length"]))<0.01 and T[i]["region"]==z["region"]:
                if best is None or abs(v[j][0]-s)<best[0]: best=(abs(v[j][0]-s),i)
            j+=1
        if best: used.add(best[1]); pairs.append((z,T[best[1]]))
        else: pairs.append((z,None))
    pairs+= [(None,t) for i,t in enumerate(T) if i not in used]
    return pairs

# ---------- workbooks
HF=PatternFill("solid",fgColor="1F4E78"); WB=Font(bold=True,color="FFFFFF")
def f(x): return float(x) if x not in ("",None) else 0.0
def brho(rows):
    v=[f(r["qgrad"])/f(r["k1"]) for r in rows if r.get("k1") and abs(f(r["k1"]))>1e-4]
    v.sort(); m=v[len(v)//2]; assert abs(v[0]-v[-1])<1e-6*abs(m),(v[0],v[-1]); return m
def values(r,br):
    """field quantities of one element; None where the quantity does not apply"""
    if r is None: return None
    k=r["_k"]
    if k.startswith("Thin"):
        o,d=f(r["k3l"])*br,f(r["k4l"])*br
        return {"B":None,"G":None,"S":None,"O":o if k.endswith("Octupole") else None,"D":d if k.endswith("Decapole") else None}
    B,G,S=f(r["bfield"]),f(r["qgrad"]),f(r["sgrad"])
    return {"B":B if k=="RBend" or B else None,"G":G if k=="Quadrupole" or G else None,
            "S":S if k=="Sextupole" or S else None,"O":None,"D":None}
Q=[("B","B [T]"),("G","Gradient [T/m]"),("S","Sext. gradient B''/2 [T/m²]"),("O","Octupole int. B'''·L [T/m²]"),("D","Decapole int. B''''·L [T/m³]")]
def code(n): return re.sub(r"\.[A-H]?\d+[LR]\d+\.[PE]$","",n)
def head(ws,r,labels):
    for i,l in enumerate(labels,1):
        c=ws.cell(r,i,l); c.font=WB; c.fill=HF; c.alignment=Alignment(wrap_text=True,vertical="center")
    ws.row_dimensions[r].height=32
for b in (1,2):
    P=match(b)
    BR={"z":brho(load("z",b)),"t":brho(load("t",b))}
    P.sort(key=lambda p:(f((p[0] or p[1])["s"])))
    wb=openpyxl.Workbook(); ws=wb.active; ws.title="Flat"
    fixed=["New name (Z)","New name (tt)","Old name (Z)","Old name (tt)","Region","Element type","Length [m]","s [m]"]
    cols=fixed+[f"{lab} {x}" for _,lab in Q for x in ("Z","tt","min","max")]
    head(ws,1,cols)
    by=collections.defaultdict(lambda:{"z":[],"t":[]})
    for z,t in P:
        e=z or t
        row=[z["new_name"] if z else "None",t["new_name"] if t else "None",z["name"] if z else "None",t["name"] if t else "None",
             e["region"],e["_k"],round(f(e["length"]),4),round(f(e["s"]),3)]
        vz,vt=values(z,BR["z"]),values(t,BR["t"])
        for q,_ in Q:
            a=vz[q] if vz else None; c=vt[q] if vt else None
            got=[x for x in (a,c) if x is not None]
            if not got: row+=[None]*4; continue
            row+=["None" if z is None else a,"None" if t is None else c,min(got),max(got)]
        ws.append(row)
        for cfg,r,v in (("z",z,vz),("t",t,vt)):
            if r is None: continue
            for q,_ in Q:
                if v[q] is None: continue
                label=code(r["new_name"])
                if label.startswith("NOT YET DEFINED"): label=r["name"]     # unnamed: keep the lattice name
                by[(label,round(f(r["length"]),3),q)][cfg].append(abs(v[q]))
    for i,c in enumerate(cols,1):
        ws.column_dimensions[get_column_letter(i)].width=18 if i<=4 else 13
    for row in ws.iter_rows(min_row=2,min_col=9):
        for c in row:
            if isinstance(c.value,float): c.number_format="0.#####"
    ws.freeze_panes="C2"; ws.auto_filter.ref=ws.dimensions
    wt=wb.create_sheet("By type")
    head(wt,1,["Type","Length [m]","Quantity (absolute value)","Elements Z","Z min","Z max","Elements tt","tt min","tt max","Min Z and tt","Max Z and tt"])
    lab=dict(Q); order=[q for q,_ in Q]
    for k in sorted(by,key=lambda k:(order.index(k[2]),k[0],k[1])):
        z,t=by[k]["z"],by[k]["t"]
        wt.append([k[0],k[1],lab[k[2]],len(z),min(z) if z else "None",max(z) if z else "None",
                   len(t),min(t) if t else "None",max(t) if t else "None",min(z+t),max(z+t)])
    for i,w in enumerate([22,11,28,11,11,11,11,11,11,13,13],1): wt.column_dimensions[get_column_letter(i)].width=w
    for row in wt.iter_rows(min_row=2,min_col=5):
        for c in row:
            if isinstance(c.value,float): c.number_format="0.#####"
    wt.freeze_panes="B2"; wt.auto_filter.ref=wt.dimensions
    p=args.output/f"FCC_ee_magnet_strength_ranges_B{b}.xlsx"; wb.save(p)
    print(p,"rows",len(P))
