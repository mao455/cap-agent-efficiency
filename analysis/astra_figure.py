"""Regenerate the Astra figures from the public tables without a model or simulator."""
from pathlib import Path
import csv

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import StrMethodFormatter
from matplotlib.patches import Patch

ROOT = Path(__file__).resolve().parents[1]
INK, MUTED, BLUE, GREEN, ORANGE = "#132e45", "#425d71", "#225785", "#117c70", "#b25323"
GRID = "#dae4eb"
plt.rcParams.update({"font.family": "DejaVu Sans", "text.color": INK, "pdf.fonttype": 42})


def rows(name):
    with (ROOT / "data/astra" / (name + ".csv")).open(encoding="utf-8") as stream:
        return list(csv.DictReader(stream))


def save(fig, stem):
    for ext in ("png", "pdf"):
        meta = {"Creator": "CaP Agent Efficiency"}
        if ext == "pdf":
            meta["CreationDate"] = None
        fig.savefig(ROOT / "reports/figures" / (stem+"."+ext), dpi=165, metadata=meta)
    plt.close(fig)


def axis_style(ax):
    ax.spines[:].set_visible(False)
    ax.tick_params(length=0, labelcolor=MUTED, pad=7)
    ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.grid(axis="x", color=GRID, linewidth=.7)
    ax.set_axisbelow(True)


def overview(runs):
    marks = {r["tag"]: r for r in rows("milestones")}
    names = {"bimanual_unlock_ipad":"Unlock", "click_mouse":"Mouse", "pick_bucket":"Bucket",
             "hammer_nail":"Hammer", "pinch_tongs":"Tongs"}
    fig = plt.figure(figsize=(11.6, 7.7))
    fig.text(.035, .935, "Output tokens before and after first interactive success", fontsize=18, weight="bold")
    fig.text(.035, .89, "GPT-6.3 Astra   /   RAX Code Mode   /   DexJoCo     •     Each row is one independent development session.",
             fontsize=10.5, color=MUTED)
    ax = fig.add_axes([.30,.145,.555,.615])
    axis_style(ax)
    ax.set_xlim(0, 38000)
    ax.set_xticks(range(0,35001,5000))
    ax.set_ylim(12.52, -.64)
    pos = [j+.45*(j>=7)+.45*(j>=9)+.45*(j>=11) for j in range(len(runs))]
    tx = ax.get_yaxis_transform()
    for x, title, ha in [(-.47,"SESSION","left"),(-.265,"TASK","left"),(-.045,"BUDGET","right"),
                         (0,"OUTPUT TO SUBMISSION","left"),(1.172,"FORMAL","right")]:
        ax.text(x,1.027,title,transform=ax.transAxes,ha=ha,fontsize=9,weight="bold",color=MUTED)
    for line in (6.72,9.17,11.62):
        ax.plot([-.47,1.175],[line,line],transform=tx,color=GRID,clip_on=False,lw=.85)
    for r,y in zip(runs,pos,strict=True):
        m = marks[r["tag"]]
        first, rest = int(m["output_at_first_win"]), int(m["later_output"])
        ax.barh(y, first, height=.64, color=BLUE)
        ax.barh(y, rest, left=first, height=.64, color=GREEN)
        ax.text(first+rest/2,y,f"{rest/(first+rest):.1%}",ha="center",va="center",fontsize=9.5,color="white",weight="bold")
        ax.text(first+rest+460,y,f"{first+rest:,}",va="center",fontsize=9.5)
        ax.text(-.47,y,r["tag"],va="center",transform=tx,fontsize=9.7,weight="bold")
        ax.text(-.265,y,names[r["task"]],va="center",transform=tx,fontsize=9.7)
        ax.text(-.045,y,r["n"]+" · "+r["effort"],ha="right",va="center",transform=tx,fontsize=9.7,color=MUTED)
        ax.text(1.17,y,r["formal_wins"]+" / 150",ha="right",va="center",transform=tx,fontsize=10,
                weight="bold",color=INK if r["formal_wins"]=="150" else ORANGE)
    ax.set_yticks([])
    fig.legend(handles=[Patch(color=BLUE,label="Through first success"),Patch(color=GREEN,label="From first success to submission")],
               loc="center left",bbox_to_anchor=(.026,.842),ncol=2,frameon=False,fontsize=10)
    fig.text(.035,.058,"Budget is the episode limit and reasoning effort. A denotes calibration. E denotes the follow-up stage.",fontsize=10,color=MUTED)
    fig.text(.035,.029,"Percentages include controller development and verification. Formal evaluation is separate.",fontsize=10,color=MUTED)
    save(fig,"astra_costs")


def unlock(runs):
    cases = [r for r in runs if r["task"]=="bimanual_unlock_ipad"]
    fig = plt.figure(figsize=(10.4,4.4))
    fig.text(.035,.894,"Fewer control steps in the four-episode session",fontsize=17,weight="bold")
    fig.text(.035,.819,"Bimanual unlock   /   GPT-6.3 Astra, xhigh   /   Three independent sessions with the same formal layouts",color=MUTED,fontsize=10)
    for i,(title,values,limit,ticks) in enumerate([
        ("Development control steps",[int(r["interactive_steps"])+int(r["rehearsal_steps"]) for r in cases],8000,range(0,8001,2000)),
        ("Full-session output tokens",[int(r["output_tokens"]) for r in cases],42000,range(0,40001,10000))]):
        ax = fig.add_axes([.195+i*.42,.253,.345,.405])
        axis_style(ax)
        ax.set_title(title,loc="left",pad=12,fontsize=11,weight="bold")
        ax.set_xlim(0,limit)
        ax.set_xticks(ticks)
        ax.set_ylim(2.54,-.54)
        for j,(r,v) in enumerate(zip(cases,values,strict=True)):
            ax.barh(j,v,height=.56,color=GREEN if r["phase"]=="E1" else BLUE)
            ax.text(v+.024*limit,j,f"{v:,}",ha="left",va="center",fontsize=10,weight="bold")
        ax.set_yticks(range(len(cases)),[r["tag"]+"   ·   "+r["n"]+" ep." for r in cases] if i==0 else [])
    fig.text(.035,.101,"The four-episode run used 51.4% fewer steps and 7.6% more output tokens than the mean of the two eight-episode runs.",fontsize=9.6,color=MUTED)
    fig.text(.035,.048,"One short run cannot establish a budget effect. Formal evaluation steps are excluded.",fontsize=9.6,color=MUTED)
    save(fig,"astra_unlock")


if __name__ == "__main__":
    data = rows("sessions")
    overview(data)
    unlock(data)
