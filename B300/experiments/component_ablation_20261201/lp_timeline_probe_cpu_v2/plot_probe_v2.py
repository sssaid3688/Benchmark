#!/usr/bin/env python3
"""Plot actual v2 globaltimer records; no GPU imports or synthetic measurements."""
import csv
import hashlib
import html
import json
from pathlib import Path
import statistics
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.patches import Patch
from decode_probe import decode

HERE = Path(__file__).resolve().parent
OUT = HERE / 'figures'
NAMES = ['S wait', 'S ready -> P published', 'row_sum program span', 'stats-empty wait']
KEYS = ['S_wait', 'S_to_P_program', 'rowsum_program', 'stats_empty_wait']
COLORS = ['#386cb0', '#12a89d', '#f3ba46', '#9c6ade']
PERTURBATION = {170100: (257.953433 / 253.151493 - 1) * 100,
                510300: (2524.091231 / 2512.749726 - 1) * 100}
all_rows, figures, summary = [], [], []
for sequence in (170100, 510300):
    path = OUT / f'probe_{sequence}.json'
    raw = path.read_bytes()
    data = json.loads(raw)
    _, validation = decode(data)
    assert validation['pass'], validation
    for window in range(2):
        first = data['windows'][window][0]
        block = [data['probe'][(window * 8 + step) * 5:(window * 8 + step + 1) * 5] for step in range(8)]
        origin = block[0][0]
        # Preserve integer ns differences before converting to plotting floats.
        offsets = [(x[0] - origin) / 1000 for x in block]
        segments = [[x[i + 1] - x[i] for i in range(4)] for x in block]
        gaps = [block[i + 1][0] - block[i][-1] for i in range(7)]
        for i in range(8):
            row = {'S': sequence, 'window': 'early' if window == 0 else 'late', 'j': first + i,
                   'window_offset_ns': block[i][0] - origin,
                   **dict(zip((k + '_ns' for k in KEYS), segments[i])),
                   'covered_span_ns': block[i][-1] - block[i][0],
                   'gap_to_next_step_ns': gaps[i] if i < 7 else None}
            all_rows.append(row)
        stats = {'sequence': sequence, 'window': 'early' if window == 0 else 'late',
                 'j_first': first, 'j_last': first + 7, 'source_sha256': hashlib.sha256(raw).hexdigest(),
                 'time_unit': 'ns', 'sampled_steps': 8, 'last_launch_only': True,
                 'observed_on_best_vs_off_best_overhead_pct': PERTURBATION[sequence],
                 'mean_covered_span_ns': statistics.mean(sum(x) for x in segments),
                 'mean_gap_to_next_step_ns': statistics.mean(gaps),
                 'segments': {name: {'mean_ns': statistics.mean(x[i] for x in segments),
                                      'median_ns': statistics.median(x[i] for x in segments),
                                      'min_ns': min(x[i] for x in segments),
                                      'max_ns': max(x[i] for x in segments)} for i, name in enumerate(KEYS)},
                 'not_baseline_component_percentages': True,
                 'selection': data['selected']}
        summary.append(stats)
        plt.rcParams.update({'font.family': 'DejaVu Sans', 'font.size': 10, 'svg.fonttype': 'none'})
        fig, (ax0, ax1) = plt.subplots(2, 1, figsize=(13, 7), gridspec_kw={'height_ratios': [1, 3]})
        fig.subplots_adjust(top=.84, bottom=.23, left=.10, right=.98, hspace=.47)
        label = stats['window']
        fig.suptitle(f'LP-FA4 / B300 | (1,40,{sequence},128) | softmax0 | {label} j={first}..{first+7}',
                     x=.10, ha='left', fontsize=14, weight='bold')
        for i, values in enumerate(segments):
            left = offsets[i]
            for duration, color in zip(values, COLORS):
                ax0.broken_barh([(left, duration / 1000)], (.1, .65), facecolors=color, edgecolors='white', linewidth=.4)
                left += duration / 1000
            ax0.text(offsets[i] + sum(values) / 2000, .82, str(first+i), ha='center', fontsize=8)
        ax0.set(ylim=(0, 1.05), yticks=[], xlabel='Actual globaltimer position relative to window start (us)')
        ax0.spines[['top', 'right', 'left']].set_visible(False)
        ax0.grid(axis='x', alpha=.18)
        for i, values in enumerate(segments):
            left = 0
            for duration, color in zip(values, COLORS):
                ax1.barh(i, duration / 1000, left=left, color=color, height=.70, edgecolor='white', linewidth=.4)
                if duration >= 110:
                    ax1.text(left + duration / 2000, i, str(duration), ha='center', va='center', fontsize=8,
                             color='white' if color in (COLORS[0], COLORS[3]) else '#14313a')
                left += duration / 1000
        ax1.set(yticks=range(8), yticklabels=[f'j={first+i}' for i in range(8)], xlabel='Time since each sampled step began (us); labels are ns')
        ax1.invert_yaxis()
        ax1.spines[['top', 'right']].set_visible(False)
        ax1.grid(axis='x', alpha=.16)
        ax1.set_axisbelow(True)
        fig.legend([Patch(facecolor=c) for c in COLORS], NAMES, loc='upper left', bbox_to_anchor=(.095, .935), ncol=4, frameon=False)
        fig.text(.10, .055,
                 f'Observed local sample: CTA0 / head0 / Q-work0 / lane0. Last captured launch only. '
                 f'Best observed probe overhead: +{PERTURBATION[sequence]:.2f}%.\n'
                 'Program/wait spans include probe overhead. No MMA execution duration or whole-kernel component share is inferred.',
                 fontsize=9, color='#374151')
        stem = f'lp_softmax0_s{sequence}_{label}_v2'
        fig.savefig(OUT / (stem + '.svg'))
        fig.savefig(OUT / (stem + '.png'), dpi=180)
        plt.close(fig)
        figures.append({'stem': stem, 'title': f'S={sequence} {label}', 'summary': stats})
with (OUT / 'segments.csv').open('w', newline='', encoding='utf-8') as stream:
    writer = csv.DictWriter(stream, fieldnames=list(all_rows[0]))
    writer.writeheader()
    writer.writerows(all_rows)
(OUT / 'summary.json').write_text(json.dumps({'status': 'ACTUAL_GLOBALTIMER_LOCAL_SAMPLES', 'rows': summary}, indent=2) + '\n')
document = ['<!doctype html><html lang="zh"><meta charset="utf-8"><title>LP-FA4 B300 softmax0 流水采样</title>',
            '<style>body{font:16px system-ui;margin:32px auto;max-width:1280px;color:#182435}svg{max-width:100%;height:auto}section{margin:36px 0;border-top:1px solid #ddd}table{border-collapse:collapse}td,th{padding:8px 12px;border-bottom:1px solid #ddd}.note{color:#586474;line-height:1.6}</style>',
            '<h1>LP-FA4 / B300：softmax0 真实局部流水采样</h1>',
            '<p class="note">来自 GPU globaltimer 的真实记录，未对绝对纳秒数先转浮点；差值计算保留整数精度。仅 CTA0、head0、Q-work0、lane0，每窗 8 步，每个 shape 保存第一个 probe 批次的最后一次 launch。不同批次性能最佳值与这条时间轴不是同一次 launch 的绑定因果证据。</p>',
            '<p class="note">S 等待短，表示该样本中等待检查返回快；不能证明全核没有 QK 等待。stats-empty 等待保护可复用统计槽，涉及双 Q 协议，不能标成 O correction 算术时间。跨度含插桩开销；不提供原 baseline 组件占比或异步 MMA 执行时间。</p>']
for item in figures:
    document.append('<section><h2>' + html.escape(item['title']) + '</h2>')
    svg = (OUT / (item['stem'] + '.svg')).read_text(encoding='utf-8')
    document.append(svg[svg.index('<svg'):])
    document.append('<table><tr><th>阶段</th><th>平均 ns</th><th>范围 ns</th></tr>')
    for key, name in zip(KEYS, NAMES):
        stat = item['summary']['segments'][key]
        document.append(f'<tr><td>{html.escape(name)}</td><td>{stat["mean_ns"]:.1f}</td><td>{stat["min_ns"]}–{stat["max_ns"]}</td></tr>')
    document.append('</table></section>')
document.append('</html>')
(OUT / 'index.html').write_text('\n'.join(document), encoding='utf-8')
print(json.dumps({'figures': len(figures), 'summary': summary}, indent=2))
