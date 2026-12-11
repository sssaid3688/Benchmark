"""Standalone plots of validated actual row-sum R/W/T captures. CPU only."""
import argparse
import hashlib
import html
import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--analysis',type=Path,required=True);ap.add_argument('--output',type=Path,required=True)
    a=ap.parse_args();report=json.loads(a.analysis.read_text(encoding='utf-8'))
    assert report['status']=='CPU_V2_ROWSUM_CAPTURES_ANALYZED' and report['GPU_launches']==0
    assert not a.output.exists();a.output.mkdir(parents=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','svg.fonttype':'none','axes.spines.top':False,'axes.spines.right':False})
    arms={r['folder']:r for r in report['arms']};figures=[]
    for batch in report['batches']:
        sequence=batch['shape'][2]
        for pair in batch['probe_row_sum_pairs']:
            keep=arms[pair['keep_folder']];freeze=arms[pair['freeze_folder']]
            for window in ['early','late']:
                k=[x for x in keep['step_intervals'] if x['window']==window]
                f=[x for x in freeze['step_intervals'] if x['window']==window]
                assert len(k)==len(f)==8 and [r['step'] for r in k]==[r['step'] for r in f]
                Rk=np.array([x['R_ns'] for x in k]);Wk=np.array([x['W_ns'] for x in k])
                Rf=np.array([x['R_ns'] for x in f]);Wf=np.array([x['W_ns'] for x in f])
                dR=Rf-Rk;dW=Wf-Wk;dT=dR+dW;x=np.arange(8);width=.36
                fig,(ax,delta)=plt.subplots(2,1,figsize=(15,8.8),gridspec_kw={'height_ratios':[2.2,1.15]},sharex=True)
                fig.suptitle(f'H40 · S={sequence} · {window} · softmax0 local sample',x=.06,ha='left',fontsize=19,weight='bold',y=.975)
                fig.text(.06,.925,f'Mean ns  |  keep: R {Rk.mean():.1f}, W {Wk.mean():.1f}, T {(Rk+Wk).mean():.1f}   '
                         f'freeze: R {Rf.mean():.1f}, W {Wf.mean():.1f}, T {(Rf+Wf).mean():.1f}',fontsize=12)
                ax.bar(x-width/2,Rk,width,color='#2563eb',label='R: P publication → sum boundary')
                ax.bar(x-width/2,Wk,width,bottom=Rk,color='#d97706',label='W: stats-empty wait')
                ax.bar(x+width/2,Rf,width,color='#2563eb',hatch='///',edgecolor='white',label='Freeze (hatched); keep (solid)')
                ax.bar(x+width/2,Wf,width,bottom=Rf,color='#d97706',hatch='///',edgecolor='white')
                ax.set_ylabel('Observed program span (ns)');ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
                ax.legend(loc='upper right',fontsize=10,ncol=1)
                ax.margins(y=.28)
                delta.bar(x-.18,dR,.34,color='#2563eb',label='ΔR')
                delta.bar(x+.18,dW,.34,color='#d97706',label='ΔW')
                delta.plot(x,dT,'o-',color='#111827',lw=1.7,label='ΔT = ΔR + ΔW')
                delta.axhline(0,color='#475569',lw=.8)
                delta.set_ylabel('Freeze − keep (ns)');delta.set_xlabel('KV processing step j (same positions, separate launches)')
                delta.set_xticks(x,[str(row['step']) for row in k]);delta.grid(axis='y',alpha=.2);delta.set_axisbelow(True)
                delta.legend(loc='best',ncol=3,fontsize=10)
                fig.text(.06,.133,f'Mean difference: ΔR {dR.mean():+.1f} ns, ΔW {dW.mean():+.1f} ns, ΔT {dT.mean():+.1f} ns. '
                         f'Last kernel: keep {keep["last_main_kernel_ms"]:.3f} ms / freeze {freeze["last_main_kernel_ms"]:.3f} ms.',fontsize=11)
                fig.text(.06,.101,f'Raw probe eligibility: keep={keep["original_eligible_for_observed_gap_comparison"]}, '
                         f'freeze={freeze["original_eligible_for_observed_gap_comparison"]}. Original labels are retained in analysis.json.',fontsize=10,color='#475569')
                fig.text(.06,.067,'Each trace is the LAST captured launch, not necessarily the best. Both softmax roles are frozen; only softmax0 is sampled.',fontsize=10,color='#475569')
                fig.text(.06,.036,'Fixed-schedule NOP diagnostic: remaining scheduling/probe costs stay in R. Freeze changes normalization. Local spans are not whole-kernel percentages.',fontsize=10,color='#475569')
                fig.subplots_adjust(left=.075,right=.98,top=.87,bottom=.205,hspace=.13)
                name=f'rowsum_s{sequence}_{window}_pair{pair["occurrence"]}'
                for ext in ['svg','png']:fig.savefig(a.output/f'{name}.{ext}',dpi=180,facecolor='white')
                plt.close(fig)
                figures.append(dict(name=name,sequence=sequence,window=window,pair=pair['occurrence'],
                    keep_means=dict(R=float(Rk.mean()),W=float(Wk.mean()),T=float((Rk+Wk).mean())),
                    freeze_means=dict(R=float(Rf.mean()),W=float(Wf.mean()),T=float((Rf+Wf).mean())),
                    differences=dict(R=float(dR.mean()),W=float(dW.mean()),T=float(dT.mean()))))
    parts=['<!doctype html><meta charset="utf-8"><title>row_sum 与 stats-empty 实测对照</title>',
           '<style>body{font:16px system-ui;max-width:1450px;margin:auto;padding:24px;color:#172033}svg{width:100%;height:auto}section{margin:32px 0;border-top:1px solid #ddd}p{line-height:1.7}</style>',
           '<h1>row_sum 与 stats-empty 实测对照</h1>',
           '<p>R为P发布到sum边界，W为stats-empty等待，T=R+W。每窗8个softmax0局部位置，keep/freeze来自不同launch；图显示最后一次采样，不自动对应最快内核。两组softmax同时freeze，不能把W变化全归因于softmax0。</p>',
           '<p>原始监控标签和不确定性保留在analysis.json。freeze改变归一化，属于诊断；NOP保留排程，不等于重新编译完全删除该计算。</p>']
    for item in figures:
        parts+=['<section>',f'<h2>S={item["sequence"]} · {item["window"]}</h2>',(a.output/(item['name']+'.svg')).read_text(encoding='utf-8'),'</section>']
    parts.append('<p>分析文件 SHA256: '+html.escape(sha(a.analysis))+'</p>')
    (a.output/'index.html').write_text('\n'.join(parts),encoding='utf-8')
    summary=dict(status='PLOTTED_VALIDATED_ACTUAL_ROWSUM_CAPTURES',GPU_launches=0,analysis_sha256=sha(a.analysis),figures=figures)
    (a.output/'figure_summary.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
    files={p.name:dict(bytes=p.stat().st_size,sha256=sha(p)) for p in a.output.iterdir() if p.is_file()}
    (a.output/'manifest.json').write_text(json.dumps(dict(source=summary,files=files),indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(status=summary['status'],figures=len(figures),output=str(a.output))))

if __name__=='__main__':main()
