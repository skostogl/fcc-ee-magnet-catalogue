#!/usr/bin/env python
"""Circuit counts workbook: arcs and dispersion suppressors, and the insertions.

Reads the published beam-1 catalogue workbooks and writes
circuits_whole_machine.xlsx (sheets Global, Arcs+DS, Technical insertions,
Experimental insertions), then prints cross-checks against the Cover sheets.

    python tools/circuits_workbook.py --catalogue LCC_108
"""
import argparse, collections, re
from pathlib import Path
import openpyxl
from openpyxl.styles import Font,PatternFill,Alignment,Border,Side

ROOT=Path(__file__).resolve().parents[1]
ap=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument("--catalogue",type=Path,default=ROOT/"LCC_108",help="folder of the FCC_Magnet_Report workbooks")
ap.add_argument("--output",type=Path,default=Path("circuits_whole_machine.xlsx"))
args=ap.parse_args()
LC=str(args.catalogue)+"/"
OUT=args.output

# ---------- every element of one catalogue, with its display code
REG=re.compile(r"(ARC|DS|INS)\d")
def side(n):
    m=re.search(r"\d([LR])\d",n); return m.group(1) if m else None
GROUP={"RBend":"Dipoles","Quadrupole":"Quadrupoles","Sextupole":"Sextupoles",
       "Multipole":"Octupoles, decapoles","Corrector":"Correctors"}
def display_code(code,lat):
    if code!="NOT YET DEFINED": return code
    n=re.sub(r"\.\d+(\.p)?$","",re.sub(r"\.p$","",lat))
    n=re.sub(r"(q[fd]\d+)g(?=_|$)","\\1f",n) if not n.startswith("dq") else n
    return "Unnamed ("+n+")"
def collect(cfg):
    wb=openpyxl.load_workbook(LC+f"FCC_Magnet_Report_{cfg}_beam_1.xlsx",read_only=True)
    out=[]
    def put(reg,name,lat,typ):
        code=name.split(".")[0]
        out.append(dict(reg=reg,side=side(name),dc=display_code(code,lat or ""),grp=GROUP.get(typ,"Other"),name=name))
    for r in wb["Elements_Flat"].iter_rows(min_row=3,values_only=True):
        if isinstance(r[0],str) and REG.match(str(r[2])): put(str(r[2]),r[0],r[1],r[5])
    for r in wb["Higher_Multipoles"].iter_rows(values_only=True):
        if isinstance(r[0],str) and re.match(r"(MCOX|MO|MCD)\.",r[0]) and REG.match(str(r[4])): put(str(r[4]),r[0],r[1],"Multipole")
    for r in wb["Correctors_BPMs"].iter_rows(min_row=3,values_only=True):
        if isinstance(r[0],str) and REG.match(str(r[4])) and r[3] in("Horizontal Corrector","Vertical Corrector"):
            put(str(r[4]),r[0],r[1],"Corrector")
    return out

# ---------- arc tables
ARCS=[("12",1,2),("23",2,3),("34",3,4),("45",4,5),("56",5,6),("67",6,7),("78",7,8),("81",8,1)]
def load(cfg):
    wb=openpyxl.load_workbook(LC+f"FCC_Magnet_Report_{cfg}_beam_1.xlsx",read_only=True)
    E=[dict(reg=str(r[2]),name=r[0],lat=r[1] or "",circ=str(r[3]),add=str(r[4] or ""),typ=r[5]) for r in wb["Elements_Flat"].iter_rows(min_row=3,values_only=True) if isinstance(r[0],str) and re.match(r"(ARC|DS|INS)\d",str(r[2]))]
    M=[dict(reg=str(r[4]),name=r[0]) for r in wb["Higher_Multipoles"].iter_rows(values_only=True) if isinstance(r[0],str) and re.match(r"MO\.",r[0]) and re.match(r"DS",str(r[4]))]
    C=[dict(reg=str(r[4]),h=r[3]=="Horizontal Corrector") for r in wb["Correctors_BPMs"].iter_rows(min_row=3,values_only=True) if isinstance(r[0],str) and r[3] in("Horizontal Corrector","Vertical Corrector") and re.match(r"(ARC|DS|INS)\d",str(r[4]))]
    cov={r[0]:r[1] for r in wb["Cover"].iter_rows(values_only=True) if r[0]}
    return E,M,C,cov
DATA={c:load(c) for c in "zt"}
def arc_table(cfg,ab,a,b):
    E,M,C,_=DATA[cfg]; regs={f"DS{a}R":0,f"ARC{ab}":1,f"DS{b}L":2}
    el=[e for e in E if e["reg"] in regs]
    def cnt(sel):
        v=[0,0,0]; 
        for e in sel: v[regs[e["reg"]]]+=1
        return v
    def circs(sel): 
        d=collections.defaultdict(lambda:[0,0,0])
        for e in sel: d[e["circ"]][regs[e["reg"]]]+=1
        return d
    rows=[]
    def add(label,circuits,mpc,v,sizes=None): rows.append(dict(label=label,circ=circuits,mpc=mpc,v=v,sizes=sizes or []))
    main=lambda e:e["circ"].startswith("CIRCUIT_") 
    dip=[e for e in el if e["typ"]=="RBend" and main(e)]; d=circs(dip)
    add("Main dipoles (common for 2 beams)",len(d),None,cnt(dip),[sum(x) for x in d.values()])
    tap=[e for e in el if "tapering" in e["add"]]; d=circs([dict(e,circ=e["add"]) for e in tap])
    add("Main dipoles for tapering (different for the two beams)",len(d),None,cnt(tap),[sum(x) for x in d.values()])
    for lab,suf in (("Quads QD, left half","_l_qd"),("Quads QD, right half","_r_qd"),("Quads QF, left half","_l_qf"),("Quads QF, right half","_r_qf")):
        s=[e for e in el if e["typ"]=="Quadrupole" and e["circ"].endswith(suf)]; d=circs(s)
        add(lab,len(d),None,cnt(s),[sum(x) for x in d.values()])
    sq=[e for e in el if e["typ"]=="Quadrupole" and e["circ"].startswith("STANDALONE")]
    add("Standalone quads (DS)",len(sq),1,cnt(sq),[1])
    for lab,pat in (("Sextupoles SF (SF1A-SF4A)",r"_sf(\d)a$"),("Sextupoles SD (SD1A-SD4A)",r"_sd(\d)a$")):
        s=[e for e in el if e["typ"]=="Sextupole" and re.search(pat,e["circ"])]; d=circs(s)
        fam={int(re.search(pat,c).group(1)):sum(x) for c,x in d.items()}
        add(lab,len(d),None,cnt(s),fam)
    ss=[e for e in el if e["typ"]=="Sextupole" and e["name"].startswith("MSS.")]
    add("Skew sextupoles SSXT (a3)",len(ss),1,cnt(ss),[1])
    sa=[e for e in el if e["typ"]=="Sextupole" and e["circ"].startswith("STANDALONE") and not e["name"].startswith("MSS.")]
    add("Standalone sextupoles (DS)",len(sa),1,cnt(sa),[1])
    mo=[dict(reg=m["reg"]) for m in M if m["reg"] in regs]
    add("Octupoles MO (DS)",len(mo),1,cnt(mo),[1])
    ch=[c for c in C if c["reg"] in regs and c["h"]]; cv=[c for c in C if c["reg"] in regs and not c["h"]]
    add("Correctors H",len(ch),1,cnt(ch),[1]); add("Correctors V",len(cv),1,cnt(cv),[1])
    qm=[e for e in el if e["typ"]=="Quadrupole" and main(e)]
    add("Quadrupole trim in every quadrupole (without the standalone ones)",len(qm),1,cnt(qm),[1])
    sx=[e for e in el if e["typ"]=="Sextupole" and not e["name"].startswith("MSS.")]
    add("Skew quadrupole trim in every sextupole (SSXT excluded)",len(sx),1,cnt(sx),[1])
    rf=[e for e in el if e["add"].endswith("_trim")]; d=circs([dict(e,circ=e["add"]) for e in rf])
    add("TENTATIVE: individual tapering of the RF dipoles in the DS",len(d),None,cnt(rf),[sum(x) for x in d.values()])
    return rows

def add_totals(rows):
    L={r["label"]:r for r in rows}
    qn=["Quads QD, left half","Quads QD, right half","Quads QF, left half","Quads QF, right half","Standalone quads (DS)"]
    sn=["Sextupoles SF (SF1A-SF4A)","Sextupoles SD (SD1A-SD4A)","Standalone sextupoles (DS)"]
    tot=lambda names:[sum(L[n]["v"][k] for n in names) for k in range(3)]
    return rows+[dict(label="Total quadrupoles",circ="",mpc="",v=tot(qn),sizes=[],blank=True,bold=True),
                 dict(label="Total sextupoles (without SSXT)",circ="",mpc="",v=tot(sn),sizes=[],blank=True,bold=True)]

def fmt_mpc(r):
    if r.get('blank'): return r['mpc']
    s=r["sizes"]
    if isinstance(s,dict):  # sextupole families
        items=sorted(s.items()); groups=[]
        for f,n in items:
            if groups and groups[-1][0]==n: groups[-1][1].append(f)
            else: groups.append([n,[f]])
        lab="SF" if "SF" in r["label"] else "SD"
        if len(groups)==1: return f"{groups[0][0]} each"
        return " / ".join(f"{n} each ({lab}{fs[0]}-{fs[-1]})" if len(fs)>1 else f"{n} ({lab}{fs[0]})" for n,fs in groups)
    if r["mpc"] is not None: return r["mpc"]
    if not s: return "-"
    c=collections.Counter(s); mode=c.most_common(1)[0][0]; oth=sorted(set(s)-{mode},reverse=True)
    return mode if not oth else f"{mode} ({' and '.join(map(str,oth))} next to IP6)"
def total_tables(cfg):
    T=[arc_table(cfg,*a) for a in ARCS]; out=[]
    for i in range(len(T[0])):
        rs=[t[i] for t in T]; label=rs[0]["label"]
        v=[sum(r["v"][k] for r in rs) for k in range(3)]
        sizes=[]
        if isinstance(rs[0]["sizes"],dict):
            sizes={}
            for r in rs:
                for f,n in r["sizes"].items(): sizes.setdefault(f,set()).add(n)
            sizes={f:max(n) for f,n in sizes.items()}
        else:
            for r in rs: sizes+=r["sizes"]
        out.append(dict(label=label,circ=sum(r["circ"] for r in rs),mpc=rs[0]["mpc"],v=v,sizes=sizes))
    return out
# ---------- insertion tables
def ins_items(cfg):
    return [r for r in collect(cfg) if r["reg"].startswith("INS")]
ORDER=["MBX","MBIB","MBIA","MBD","MBS","MQXDA","MQXDB","MQXF","MQM","MQMN","MQMC","MQML","MQA","MQB","MQAR","MQBRL","MSA","MSX","MSC","MCOX","MCD","MCBH","MCBV"]
GORD=["Dipoles","Quadrupoles","Sextupoles","Octupoles, decapoles","Correctors H","Correctors V","Other"]
def g2(e): return "Correctors H" if e["dc"]=="MCBH" else "Correctors V" if e["dc"]=="MCBV" else e["grp"]
def okey(c): return (ORDER.index(c) if c in ORDER else 99,c)
ITEMS={c:ins_items(c) for c in "zt"}
def ins_cnt(cfg,ip):
    T=collections.defaultdict(lambda:[0,0])
    for e in ITEMS[cfg]:
        if e["reg"]==f"INS{ip}": T[(g2(e),e["dc"])][0 if e["side"]=="L" else 1]+=1
    return T
# ---------- workbook
HF=PatternFill("solid",fgColor="1F1F5C"); GF=PatternFill("solid",fgColor="E7E6F2"); thin=Side(style="thin",color="B0B0D0"); B=Border(top=thin,bottom=thin,left=thin,right=thin)
OPT="LCC_108.4.0"
def hdr(ws,r,vals):
    for j,h in enumerate(vals,1):
        c=ws.cell(r,j,h); c.font=Font(bold=True,color="FFFFFF"); c.fill=HF; c.alignment=Alignment(horizontal="center",vertical="center",wrap_text=True); c.border=B
def row(ws,r,vals,bold=False,fill=None):
    for j,v in enumerate(vals,1):
        c=ws.cell(r,j,v); c.border=B; c.alignment=Alignment(horizontal="left" if j==1 else "center",vertical="center",wrap_text=True)
        if bold: c.font=Font(bold=True)
        if fill: c.fill=fill
def title(ws,t):
    ws.cell(1,1,t).font=Font(bold=True,size=14); ws.cell(2,1,OPT)
def sub(ws,r,t): ws.cell(r,1,t).font=Font(bold=True,size=12)
def widths(ws,first=62,rest=14,n=14,mpc=30):
    ws.column_dimensions["A"].width=first; ws.column_dimensions["B"].width=11; ws.column_dimensions["C"].width=mpc
    for k in range(4,4+n): ws.column_dimensions[openpyxl.utils.get_column_letter(k)].width=rest
def arc_block(ws,r,heading,rows,cols):
    sub(ws,r,heading); r+=1; hdr(ws,r,["Group","Circuits","Magnets per circuit","Total magnets"]+cols); r+=1
    for x in add_totals(rows): row(ws,r,[x["label"],x["circ"],fmt_mpc(x),sum(x["v"])]+x["v"],bold=x.get("bold",False)); r+=1
    return r+1
wb=openpyxl.Workbook()
# ---- Global
ws=wb.active; ws.title="Global"; title(ws,"FCC-ee magnet circuits: full machine, arcs and dispersion suppressors")
TZ=total_tables("z"); TT=total_tables("t")
r=4; sub(ws,r,"Arcs and dispersion suppressors, 8 arcs"); r+=1
hdr(ws,r,["Group","Circuits (Z)","Magnets per circuit (Z)","Total magnets (Z)","DS right of IP (Z)","ARC (Z)","DS left of IP (Z)","Circuits (tt)","Total magnets (tt)","DS right of IP (tt)","ARC (tt)","DS left of IP (tt)"]); r+=1
for z,t in zip(add_totals(TZ),add_totals(TT)): row(ws,r,[z["label"],z["circ"],fmt_mpc(z),sum(z["v"])]+z["v"]+[t["circ"],sum(t["v"])]+t["v"],bold=z.get("bold",False)); r+=1
r+=1
widths(ws,n=14)
# ---- Arcs+DS
wa=wb.create_sheet("Arcs+DS"); title(wa,"FCC-ee magnet circuits: arcs and dispersion suppressors, Z")
r=4
for (ab,a,b) in ARCS:
    r=arc_block(wa,r,f"ARC{ab} with DS{a}R and DS{b}L",arc_table("z",ab,a,b),[f"DS{a}R",f"ARC{ab}",f"DS{b}L"])
widths(wa,n=4)
# ---- insertions
def ins_sheet(name,ips,head):
    w=wb.create_sheet(name); title(w,head); r=4
    for i in ips:
        sub(w,r,f"IP{i}"); r+=1
        hdr(w,r,["Group","Circuits (Z)","Magnets per circuit","Left of IP (Z)","Right of IP (Z)","Circuits (tt)","Left of IP (tt)","Right of IP (tt)"]); r+=1
        Z=ins_cnt("z",i); T=ins_cnt("t",i); ks=sorted(set(Z)|set(T),key=lambda k:(GORD.index(k[0]),okey(k[1]))); last=None; sz=st=0
        for g,c in ks:
            if g!=last: row(w,r,[g]+[""]*7,bold=True,fill=GF); r+=1; last=g
            a,b=Z[(g,c)]; x,y=T[(g,c)]
            row(w,r,["  "+c,a+b,1,a,b,x+y,x,y]); sz+=a+b; st+=x+y; r+=1
        row(w,r,["All magnets",sz,"","","",st,"",""],bold=True); r+=2
    widths(w,first=36,rest=14,n=6,mpc=18)
ins_sheet("Technical insertions",[2,4,6,8],"FCC-ee magnet circuits: technical insertions, every magnet individually powered")
ins_sheet("Experimental insertions",[1,3,5,7],"FCC-ee magnet circuits: experimental insertions, every magnet individually powered")
wb.save(OUT)
# ---------- cross-checks
print("sheets",wb.sheetnames)
for cfg,T in (("z",TZ),("t",TT)):
    cov=DATA[cfg][3]; L={x["label"]:x for x in T}
    s=lambda lab:sum(L[lab]["v"])
    ins=collections.Counter(); 
    for e in ITEMS[cfg]: ins[e["grp"] if g2(e)==e["grp"] else g2(e)]+=1
    print(cfg,"dipoles",s("Main dipoles (common for 2 beams)"),"+ins",ins["Dipoles"],"=",s("Main dipoles (common for 2 beams)")+ins["Dipoles"],"cover",cov["Total dipoles"])
    q=sum(L[k]["v"][0]+L[k]["v"][1]+L[k]["v"][2] for k in ["Standalone quads (DS)"])+s("Quadrupole trim in every quadrupole (without the standalone ones)")
    qi=ins["Quadrupoles"]
    print(cfg,"quads",q,"+ins",qi,"=",q+qi,"cover",cov["Total quadrupoles"])
    sx=s("Skew quadrupole trim in every sextupole (SSXT excluded)")+s("Skew sextupoles SSXT (a3)"); si=ins["Sextupoles"]
    print(cfg,"sext",sx,"+ins",si,"=",sx+si,"cover",cov["Total sextupoles"])
    print(cfg,"MO",s("Octupoles MO (DS)"),"MOX",sum(1 for e in ITEMS[cfg] if e["dc"]=="MCOX"),"MCD",sum(1 for e in ITEMS[cfg] if e["dc"]=="MCD"),"cover oct/dec",cov["Thin octupoles"],cov["Thin decapoles"])
    ch=s("Correctors H")+sum(1 for e in ITEMS[cfg] if e["dc"]=="MCBH"); cv=s("Correctors V")+sum(1 for e in ITEMS[cfg] if e["dc"]=="MCBV")
    print(cfg,"corr H/V",ch,cv,"cover",cov["Horizontal correctors"],cov["Vertical correctors"])
print("tt vs Z arc table rows that differ:",[ (a["label"],a["circ"],b["circ"],a["v"],b["v"]) for a,b in zip(TZ,TT) if (a["circ"],a["v"])!=(b["circ"],b["v"])])
print("sum of 8 arc tables == global rows:", all(sum(arc_table("z",*a)[i]["circ"] for a in ARCS)==TZ[i]["circ"] for i in range(len(TZ))))
