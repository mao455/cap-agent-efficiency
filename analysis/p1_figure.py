"""P1-only plot with unique authors on the left and paired checks of one program on the right."""
from pathlib import Path
import csv, sys, os, json
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.patches import Patch
R=Path(__file__).resolve().parents[1]
read=lambda p: list(csv.DictReader((R/p).open()))
order=['B02-01','M02-01','I02-01','B04-01','H04-01','T04-02','I04-01']
names=['Bucket','Mouse','Unlock','Bucket','Hammer','Tongs','Unlock']
stats={x['tag']:x for x in read('data/rehearsals.csv') if x['tag'] in order}
assert set(stats)==set(order)
worlds=read('data/episodes.csv')
obs=read('data/p1_diagnostic_d01.csv')
a=[x for x in obs if x['tag']=='I04-01']
data={(x['arm'],int(x['layout'])):x for x in a}
assert len(data)==12
fig,(left,right)=plt.subplots(1,2,figsize=(10.8,4.15),gridspec_kw={'width_ratios':[1.25,1]})
fig.subplots_adjust(left=.14,bottom=.25,top=.80,right=.985,wspace=.43)
ink='#17354b'; blue='#bed4e8'; teal='#00796b'; rust='#bb4a23'; grey='#e6ebed'
plt.rcParams['pdf.fonttype']=42
for ax in (left,right):
    for spine in ax.spines.values():spine.set_visible(False)
    ax.tick_params(axis='both',length=0,labelcolor=ink,labelsize=9,pad=5)
for i,tag in enumerate(order):
    g=[x for x in worlds if x['tag']==tag and x['mode'] in ('interactive','rehearsal')]
    g.sort(key=lambda x:int(x['layout']))
    assert len(g)==int(stats[tag]['budget'])
    for j,row in enumerate(g):
        manual=row['mode']=='interactive'
        left.barh(i,.91,left=j-.455,height=.76,color=blue if manual else '#edd2bc')
        symbol='I' if manual else 'R'
        if row['complete']=='True':symbol+=' ✓'
        left.text(j,i,symbol,ha='center',va='center',fontsize=9,color=ink,weight='bold')
    left.text(3.82,i,'0/150' if stats[tag]['submitted']=='True' else 'No delivery',
              fontsize=9,ha='left',va='center',color=ink)
left.set_xlim(-.5,5.18); left.set_ylim(6.5,-.5)
left.set_yticks(range(7),labels=[name+'  '+tag for tag,name in zip(order,names)])
left.set_xticks([0,1,2,3,4.43],labels=['1','2','3','4','Formal'])
left.set_title('A    Exploration order by session',fontsize=12,loc='left',weight='bold',pad=13,color=ink)
left.axhline(2.5,color=grey)
left.legend(handles=[Patch(color=blue,label='I   Interactive'),Patch(color='#edd2bc',label='R   Rehearsal'),Line2D([],[],linestyle='none',marker='$✓$',color=ink,label='Success')],frameon=False,ncol=3,loc='upper left',bbox_to_anchor=(-.27,-.10),fontsize=8,columnspacing=1.1)
for i,lid in enumerate([3,100,101,102,103,104]):
    for j,key in enumerate(['released','module_registry']):
        row=data[key,lid]; success=row['success']=='True'
        right.barh(i,.96,left=j-.48,height=.86,color=teal if success else grey)
        label='Import error' if int(row['returncode']) else ('Success' if success else 'Failure')+' · '+row['steps']
        right.text(j,i,label,ha='center',va='center',color='white' if success else ink,fontsize=9)
right.set_title('B    I04-01 on matched layouts',fontsize=12,loc='left',weight='bold',pad=13,color=ink)
right.set_xticks([0,1],labels=['Original loader','Register module'])
right.set_xlim(-.5,1.5);right.set_ylim(5.5,-.5)
right.set_yticks(range(6),labels=['3*','100','101','102','103','104'])
right.set_ylabel('Development layout',color=ink,fontsize=9)
right.text(.5,-.17,'* Original rehearsal layout. Numbers are control steps.',fontsize=8,color=ink,ha='center',transform=right.transAxes)
fig.suptitle('RAX + Codex   /   Last-episode rehearsal and a loader failure',weight='bold',fontsize=14,color=ink,y=.965)
fig.text(.5,.025,'Seven development sessions. Panel B is a post hoc simulator diagnostic of one frozen program and contributes no formal scores.',ha='center',color=ink,fontsize=8.4)
for fmt in ('pdf','png'):
    fig.savefig(R/f'reports/figures/p1_verification.{fmt}',dpi=180,facecolor='white',metadata={'CreationDate':None} if fmt=='pdf' else {})
