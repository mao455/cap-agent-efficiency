"""Draw the public calibration figure from the released CSVs."""
from pathlib import Path
import csv
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.ticker import StrMethodFormatter

ROOT = Path(__file__).resolve().parents[1]
def rows(name):
    with (ROOT/"data/astra"/(name+".csv")).open() as stream:
        return list(csv.DictReader(stream))

runs = rows("sessions")
marks = {r["tag"]: r for r in rows("milestones")}
labels = {"bimanual_unlock_ipad":"Unlock", "click_mouse":"Mouse", "pick_bucket":"Bucket",
          "hammer_nail":"Hammer", "pinch_tongs":"Tongs"}
fig, ax = plt.subplots(figsize=(10.1,4.9))
fig.subplots_adjust(left=.19,right=.91,top=.76,bottom=.18)
fig.text(.035,.906,"Most output tokens came after the first interactive success",
         fontsize=16,weight="bold",color="#15283c")
fig.text(.035,.84,"RAX + DexJoCo    /    GPT-6.3 Astra, xhigh    /    8 development episodes per session",fontsize=10,color="#42566b")
for j,r in enumerate(runs):
    m = marks[r["tag"]]
    first = int(m["output_at_first_win"])
    rest = int(m["later_output"])
    ax.barh(j,first,height=.63,color="#225785",label="Through first success" if not j else None)
    ax.barh(j,rest,height=.63,left=first,color="#148477",label="From success to submission" if not j else None)
    ax.text(first+rest+480,j,f"{first+rest:,}",ha="left",va="center",fontsize=10,color="#132b40")
    ax.text(first+rest/2,j,f"{rest/(first+rest):.1%}",ha="center",va="center",fontsize=10,color="white",weight="bold")
ax.set_yticks(range(len(runs)),[labels[r["task"]]+"  "+r["tag"][-2:] for r in runs])
ax.set_xlim(0,37000)
ax.set_xticks(range(0,35001,5000))
ax.xaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
ax.invert_yaxis()
ax.spines[:].set_visible(False)
ax.tick_params(length=0,labelcolor="#42566b",pad=7)
ax.grid(axis="x",color="#e1e7ed")
ax.set_axisbelow(True)
ax.legend(loc="lower left",bbox_to_anchor=(-.015,1),ncol=2,frameon=False,fontsize=10)
fig.text(.035,.036,"Cumulative output tokens at submission. Percentages include coding and verification. Each row is one independent session.",fontsize=9,color="#42566b")
for ext in ("png","pdf"):
    fig.savefig(ROOT/"reports/figures"/("astra_costs."+ext),dpi=170,metadata={"Creator":"CaP Agent Efficiency",**({"CreationDate":None} if ext=="pdf" else {})})
