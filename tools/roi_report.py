# -*- coding: utf-8 -*-
"""ROI 命中统计报表（v2.4.22）。

读 `%LOCALAPPDATA%\\AFKJ自动化工具\\hit_stats.jsonl`（运行期自动累积），
聚合出「每个目标在每个窗口尺寸下的命中位置分布 + 建议 ROI」。

用法：
    python tools/roi_report.py            # 打印到屏幕
    python tools/roi_report.py --write    # 写入 docs/ROI-命中统计表.md
    python tools/roi_report.py --json     # 输出聚合后的原始数据

数据从哪来：`afk_bot/infra/input.py::template_match` 每次命中都会
`hit_stats.record_tpl(...)`，带上窗口尺寸、当前任务、目标名、置信度、
位置与相对比例。任务全部结束后由 scheduler 自动刷新一次表格。
"""
import argparse
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from afk_bot.infra import hit_stats   # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--write', action='store_true',
                    help='写入 docs/ROI-命中统计表.md')
    ap.add_argument('--json', action='store_true', help='输出聚合原始数据')
    ap.add_argument('--src', default=None, help='指定 jsonl 路径（默认数据目录）')
    ap.add_argument('--export-hints', action='store_true',
                    help='从真机表导出高频稳定目标 ROI 常量到 afk_bot/infra/roi_hints.py')
    args = ap.parse_args()

    rows = hit_stats.aggregate(args.src)

    if args.export_hints:
        dest = os.path.join(ROOT, 'afk_bot', 'infra', 'roi_hints.py')
        from datetime import datetime
        # 严格准入：高频 + 位置零/极小抖动 + 面积够小 + 高置信
        # 单分辨率数据只做比例化收窄，运行期由 fallback_full 兜底
        hints = {}
        for r in rows:
            if r['kind'] != 'tpl':
                # OCR 全屏识别承担界面判据，不能按单关键词收窄
                continue
            span_x = r['rx_max'] - r['rx_min']
            span_y = r['ry_max'] - r['ry_min']
            if (r['count'] >= 50 and span_x <= 0.02 and span_y <= 0.02
                    and r['area'] <= 0.05 and r['score_med'] >= 0.9):
                hints[r['target']] = r['roi_ratio']
        lines = [
            '# -*- coding: utf-8 -*-',
            '"""真机命中统计导出的高频稳定模板 ROI（勿手改）。',
            '',
            '由 tools/roi_report.py --export-hints 生成；数据来源：',
            '`%LOCALAPPDATA%\\\\AFKJ自动化工具\\\\hit_stats.jsonl`。',
            f'生成时间：{datetime.now().strftime("%Y-%m-%d %H:%M:%S")}',
            '准入：样本≥50、rx/ry 跨度≤0.02、面积≤5%、置信中位≥0.9；',
            '比例化使用，未命中由 input.template_match 全屏兜底。',
            '"""',
            'import os',
            '',
            'TPL_ROI = {',
        ]
        for name, roi in sorted(hints.items()):
            lines.append(f'    {name!r}: {roi!r},')
        lines += [
            '}',
            '',
            '',
            'def get_tpl_roi(name, origin_l, origin_t, win_w, win_h):',
            '    """把比例 ROI 换算成屏幕绝对 (x, y, w, h)；无建议时返回 None。"""',
            '    r = TPL_ROI.get(os.path.basename(str(name)))',
            '    if not r or not win_w or not win_h:',
            '        return None',
            '    x0, y0, x1, y1 = r',
            '    return (int(origin_l + x0 * win_w), int(origin_t + y0 * win_h),',
            '            int((x1 - x0) * win_w), int((y1 - y0) * win_h))',
            '',
        ]
        with open(dest, 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines))
        print(f'已导出 {len(hints)} 个高频稳定模板 ROI → {dest}')
        for name, roi in sorted(hints.items()):
            print(f'  {name}: {roi}')
        return 0

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
        return 0

    import time
    md = hit_stats.render_markdown(rows, source=time.strftime('%Y-%m-%d %H:%M:%S'))

    if args.write:
        dest = os.path.join(ROOT, 'docs', 'ROI-命中统计表.md')
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        with open(dest, 'w', encoding='utf-8') as f:
            f.write(md)
        print(f'已写入 {dest}（{len(rows)} 个目标）')
    else:
        print(md)
    return 0


if __name__ == '__main__':
    sys.exit(main())
