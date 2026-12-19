"""Route specialist models to regions and reconcile their output with pixel/OCR evidence."""
from __future__ import annotations

import re
import numpy as np

from . import visual_latex, visual_math, visual_matrix, visual_specialists as models


def _note(stats, key, count=1):
    if stats is not None:
        stats[key] = stats.get(key, 0) + count


def _formula_proposals(image, lines, legacy, focus, stats):
    proposals = []
    if models.model_path('detector'):
        try:
            proposals.extend(models.detect_formulas(image))
            _note(stats, 'detector_frames')
        except Exception:
            _note(stats, 'detector_failures')
    try:
        for row in visual_matrix.proposals(image):
            proposals = [other for other in proposals if models.overlap(other['bbox'], row['bbox']) < .55]
            proposals.append(row)
    except (ImportError, ValueError):
        pass
    for item in legacy:
        if not any(models.overlap(item['bbox'], row['bbox']) >= 0.45 for row in proposals):
            proposals.append({'bbox': item['bbox'], 'confidence': item.get('confidence') or 0.5, 'class': 'ocr_or_geometry'})
    for line in lines:
        if not re.search(r'[∫∑∏√∂]|\\(?:int|sum|frac)|[=＝]|\d[×÷^]\d', line['text']):
            continue
        if any(models.overlap(line['bbox'], row['bbox']) >= 0.4 for row in proposals):
            continue
        # A text line containing a mathematical span is a lower-priority crop
        # when the dedicated detector misses it.
        if len(line['text']) <= 80 and not re.search(r'[\u4e00-\u9fff]{5,}', line['text']):
            proposals.append({'bbox': line['bbox'], 'confidence': 0.3, 'class': 'ocr_candidate'})
    if focus:
        # Within a learner-selected formula, prefer precise detected regions;
        # also allow the selected area itself to recover missing detections.
        proposals = [row for row in proposals if models.overlap(row['bbox'], focus) > 0.04]
        if not proposals or max(models.overlap(row['bbox'], focus) for row in proposals) < 0.2:
            proposals.insert(0, {'bbox': focus, 'confidence': 1.0, 'class': 'user_selected'})
    return sorted(proposals, key=lambda row: (row['class'] != 'user_selected', row['class'] != 'matrix_geometry', row['class'] not in {'isolated', 'embedded'}, -row['confidence']))


def formula_evidence(image, lines, legacy, *, limit, focus=None, stats=None):
    if limit <= 0 or not models.model_path('formula'):
        return []
    items = []
    for proposal in _formula_proposals(image, lines, legacy, focus, stats)[:limit]:
        crop = models.crop_region(image, proposal['bbox'])
        if crop.width < 10 or crop.height < 8:
            continue
        _note(stats, 'formula_attempts')
        try:
            observed = models.recognize_formula(crop)
        except Exception:
            _note(stats, 'formula_failures')
            continue
        matrix = None
        if proposal['class'] == 'matrix_geometry' or observed and re.search(r'\\begin\s*\{(?:array|[pbvVB]?matrix)\}', observed['latex']):
            try:
                matrix = visual_matrix.recognize(crop)
            except Exception:
                pass
        if matrix:
            matrix['global_model_latex'] = observed.get('latex') if observed else None
            matrix['global_model_agreement'] = bool(observed and visual_latex.parse(observed['latex']).get('entries') == matrix['entries'])
            matrix['detection_class'] = proposal['class']
            items.append({'kind': 'formula', 'bbox': proposal['bbox'], 'text': visual_latex.summary(matrix), 'data': matrix, 'confidence': matrix['token_confidence']})
            _note(stats, 'matrix_regions')
            _note(stats, 'formula_regions')
            continue
        if not observed or not observed['complete'] or observed['token_confidence'] < 0.40 or not re.search(r'[=+*/^]|\\(?:int|sum|frac|begin|sqrt|lim|det)|\d\s*[A-Za-z]', observed['latex']):
            continue
        compact=re.sub(r'\s+|\\[,;!]','',observed['latex'])
        if compact in {r'\int',r'\sum',r'\sqrt'} or re.fullmatch(r'\^\{?\d+\.?\}?',compact):
            continue
        if proposal['bbox'][1]>.86 and re.fullmatch(r'\d+/\d+',compact):
            continue
        data = visual_latex.parse(observed['latex'])
        data.update(recognition='pix2text_mfr', model=observed['model'], token_confidence=observed['token_confidence'], detection_class=proposal['class'], detection_confidence=proposal['confidence'])
        alternatives = [row['data'] for row in legacy if models.overlap(row['bbox'], proposal['bbox']) >= 0.40]
        if alternatives:
            data['ocr_alternatives'] = [row['source'] for row in alternatives]
            agreement = any((data.get('solutions') is not None and data['solutions'] == other.get('solutions') and data.get('variable') == other.get('variable')) or
                            (data.get('result') is not None and data['result'] == other.get('result')) for other in alternatives)
            data['ocr_agreement'] = 'same_verified_result' if agreement else 'independent_recognition'
        items.append({'kind': 'formula', 'bbox': proposal['bbox'], 'text': visual_latex.summary(data), 'data': data, 'confidence': observed['token_confidence']})
        _note(stats, 'formula_regions')
    return items


def parse_table(raw: str) -> dict | None:
    lines = [line.strip() for line in re.split(r'<0x0[Aa]>[ ]*|\n+', raw) if line.strip()]
    cells = [[part.strip() for part in line.split('|')] for line in lines if '|' in line]
    if cells and cells[0][0].casefold() == 'title':
        title = ' | '.join(cells.pop(0)[1:]).strip()
    else:
        title = ''
    if len(cells) < 3 or len(cells[0]) < 2 or len(cells[0]) > 12:
        return None
    header = cells.pop(0)
    if any(len(row) != len(header) for row in cells) or len(cells) > 80:
        return None
    labels = [row[0] for row in cells]
    if not all(labels) or len(set(labels)) != len(labels):
        return None
    series = []
    for i, column in enumerate(header[1:], 1):
        points = []
        for row in cells:
            value = row[i].replace(',', '').replace('−', '-').strip()
            if not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)%?', value):
                continue
            try:
                number = float(value.rstrip('%'))
            except ValueError:
                continue
            if np.isfinite(number):
                points.append({'label': row[0], 'value': number, 'unit': '%' if value.endswith('%') else ''})
        if len(points) >= 2:
            series.append({'name': column, 'values': points})
    if not series:
        return None
    return {'title': title, 'headers': header, 'rows': cells, 'series': series}


def _chart_proposals(image, lines, geometry, focus):
    regions = [(row['bbox'], row['data']) for row in geometry if row['kind'] in {'bar_chart', 'line_chart'}]
    if focus and not regions:
        regions.append((focus, None))
    if regions:
        return regions
    # Complex plots sometimes have an axis but cannot be digitized as a single
    # calibrated bar/line chart. Detect the actual long axes before proposing
    # the chart model, avoiding ordinary text slides and diagrams.
    try:
        import cv2 as cv
        from .visual_geometry import _axis_lines

        rgb = np.asarray(image.convert('RGB'))
        h, w = rgb.shape[:2]
        bg = np.median(rgb[::8, ::8].reshape(-1, 3), axis=0)
        ink = (np.max(np.abs(rgb.astype(np.float32)-bg), axis=2) > 65).astype(np.uint8)*255
        horizontal, vertical = _axis_lines(cv, ink)
        for x, y, bw, bh in horizontal:
            for vx, vy, vw, vh in vertical:
                if bw > w*.25 and vh > h*.2 and abs(x-vx) < w*.055 and abs(y-vy-vh) < h*.06:
                    box = [max(0, (vx-w*.12)/w), max(0, (vy-h*.12)/h), min(1, (x+bw+w*.04)/w), min(1, (y+bh+h*.14)/h)]
                    ticks = [row for row in lines if re.fullmatch(r'\s*[+-]?\d+(?:\.\d+)?%?\s*', row['text']) and box[0] <= row['bbox'][0] <= box[2] and box[1] <= row['bbox'][1] <= box[3]]
                    if len(ticks) >= 2:
                        return [(box, None)]
        # Real charts frequently omit dark axes: detect aligned, filled color
        # marks or multiple thin colored traces rather than requiring a grid.
        colors=(np.ptp(rgb.astype(np.int16),axis=2)>50).astype(np.uint8)*255
        _,_,components,_=cv.connectedComponentsWithStats(colors,connectivity=8)
        rectangles=[];traces=[]
        for x,y,bw,bh,area in components[1:]:
            if area<20 or not bw or not bh:
                continue
            density=area/(bw*bh)
            if density>.65 and area>w*h*.001 and ((bw>w*.10 and bh>h*.018) or (bh>h*.10 and bw>w*.018)):
                rectangles.append((x,y,bw,bh))
            if bw>w*.30 and 2<bh<h*.6 and density<.35:
                traces.append((x,y,bw,bh))
        horizontal_bars=[row for row in rectangles if row[2]>row[3]*1.5]
        vertical_bars=[row for row in rectangles if row[3]>row[2]*1.5]
        aligned_h=len(horizontal_bars)>=3 and np.ptp([row[0] for row in horizontal_bars])<w*.09
        aligned_v=len(vertical_bars)>=3 and np.ptp([row[1]+row[3] for row in vertical_bars])<h*.09
        aligned_lines=len(traces)>=2 and np.ptp([row[0] for row in traces])<w*.15
        selected=horizontal_bars if aligned_h else vertical_bars if aligned_v else traces if aligned_lines else []
        if selected:
            box=[max(0,(min(row[0] for row in selected)-w*.17)/w),max(0,(min(row[1] for row in selected)-h*.17)/h),min(1,(max(row[0]+row[2] for row in selected)+w*.2)/w),min(1,(max(row[1]+row[3] for row in selected)+h*.16)/h)]
            return [(box,None)]
    except ImportError:
        pass
    # For a titled pie chart or stack chart without visible axes, require a
    # chart-specific textual clue and nontrivial color variation.
    if any(re.search(r'饼图|扇形图|堆叠图|pie chart|stacked chart|bar chart|line chart|折线图|柱状图', row['text'], re.I) for row in lines):
        rgb = np.asarray(image.convert('RGB'), dtype=np.int16)
        if np.mean(np.ptp(rgb, axis=2) > 70) > .015:
            return [([0, 0, 1, 1], None)]
    return []


def chart_summary(data: dict) -> str:
    values = '；'.join((series['name'] + '：' if series['name'] else '') + '、'.join(f"{row['label']}≈{row['value']:g}{row['unit']}" for row in series['values']) for series in data['series'])
    condition = {'geometry_agreement':'与像素刻度解析一致','ocr_agreement':'与画面同一行的标签和印刷数值一致','ocr_layout':'按图中印刷标签和对应色块重建','geometry_disagreement':'与像素刻度读数存在差异，需核对原图'}.get(data['verification'],'未完成独立数值核对，读数仅为模型候选值')
    return f"{'图表标注重建' if data['verification']=='ocr_layout' else 'DePlot图表转表'}：{values}。{condition}。"


def _printed_bar_table(image, lines):
    """Two printed number columns flanking colored bars, with visual row alignment."""
    rgb=np.asarray(image.convert('RGB'),dtype=np.int16);h,w=rgb.shape[:2]
    def center(row):
        a,b,c,d=row['bbox'];return (a+c)/2,(b+d)/2
    numeric=[];labels=[]
    for row in lines:
        text=row['text'].strip().replace('−','-');x,y=center(row)
        if re.fullmatch(r'[-+]?\d+(?:\.\d+)?%?',text):
            numeric.append((row,float(text.rstrip('%')),'%' if text.endswith('%') else ''))
        elif x<.30 and .20<y<.90 and 1<=len(text)<=36:
            labels.append(row)
    aligned=[]
    for label in labels:
        x,y=center(label)
        adjacent=sorted([entry for entry in numeric if center(entry[0])[0]>x+.10 and abs(center(entry[0])[1]-y)<.023],key=lambda row:center(row[0])[0])
        if len(adjacent)!=2 or center(adjacent[0][0])[0]>.63 or center(adjacent[1][0])[0]<.68:
            continue
        left,right=[center(entry[0])[0] for entry in adjacent]
        pixels=rgb[max(0,round(y*h)-3):min(h,round(y*h)+4),round(left*w):round(right*w)]
        if not pixels.size or np.mean(np.ptp(pixels,axis=2)>45)<.35:
            continue
        aligned.append((label,adjacent))
    if len(aligned)<3:
        return None
    aligned.sort(key=lambda row:center(row[0])[1]);first_y=center(aligned[0][0])[1]
    x_centers=[float(np.median([center(row[1][i][0])[0] for row in aligned])) for i in range(2)]
    headers=[]
    for i in range(2):
        nearby=[row for row in lines if .02<first_y-center(row)[1]<.12 and abs(center(row)[0]-x_centers[i])<.16 and not re.fullmatch(r'[-+]?\d+(?:\.\d+)?%?',row['text'].strip())]
        headers.append(' '.join(row['text'] for row in sorted(nearby,key=lambda row:center(row)[1])) or f'数值列{i+1}')
    series=[]
    for i in range(2):
        unit='%' if any(row[1][i][2]=='%' for row in aligned) else ''
        series.append({'name':headers[i],'values':[{'label':row[0]['text'],'value':row[1][i][1],'unit':unit} for row in aligned]})
    return {'kind':'chart_table','title':'','headers':['类别',*headers],'series':series,'rows':[[row[0]['text'],str(row[1][0][1]),str(row[1][1][1])] for row in aligned], 'verification':'ocr_layout','recognition':'ocr_printed_table','axis':{'unit':series[0]['values'][0]['unit'],'error':0.0}}


def chart_evidence(image, lines, geometry, *, limit, focus=None, stats=None):
    if not models.model_path('chart'):
        return []
    items = []
    printed=_printed_bar_table(image,lines)
    if printed:
        items.append({'kind':'chart_table','bbox':[0,0,1,1],'text':chart_summary(printed),'data':printed,'confidence':.8})
        _note(stats,'printed_chart_tables')
    if limit <= 0:
        return items
    proposals=_chart_proposals(image, lines, geometry, focus)
    if printed and not proposals:
        proposals=[([0,0,1,1],None)]
    for box, pixel in proposals[:limit]:
        _note(stats, 'chart_attempts')
        try:
            observed = models.recognize_chart(models.crop_region(image, box, padding=.06))
        except Exception:
            _note(stats, 'chart_failures')
            continue
        if not observed or not observed['complete'] or observed['token_confidence'] < .35:
            continue
        table = parse_table(observed['table'])
        if not table:
            continue
        table.update(kind='chart_table', recognition='deplot_int8', model=observed['model'], token_confidence=observed['token_confidence'], raw_table=observed['table'], verification='unverified')
        if pixel:
            values = pixel['values'] if pixel['kind']=='bar_chart' else pixel['series'][0]['values'] if len(pixel['series']) == 1 else []
            reference = {v['label']: v['value'] for v in values if v.get('label')}
            if len(table['series']) == 1:
                generated = {v['label']: v['value'] for v in table['series'][0]['values']}
                compatible_units = all(not value['unit'] or value['unit'] == pixel['axis']['unit'] for value in table['series'][0]['values'])
                if len(reference) >= 2 and reference.keys() == generated.keys() and compatible_units:
                    tolerance = max(2 * pixel['axis']['error'], .01 * max(abs(v) for v in reference.values()))
                    if all(abs(reference[key]-generated[key]) <= tolerance for key in reference):
                        table['verification'] = 'geometry_agreement'
                        table['axis'] = pixel['axis']
                        for value in table['series'][0]['values']:
                            value['unit'] = pixel['axis']['unit']
                    else:
                        table['verification'] = 'geometry_disagreement'
            elif pixel['kind']=='line_chart' and len(pixel['series'])>1:
                def normalize_label(value):
                    return re.sub(r'[^a-z0-9\u4e00-\u9fff]','',str(value).casefold())
                ref={(normalize_label(series.get('name','')),normalize_label(row['label'])):row['value'] for series in pixel['series'] for row in series['values'] if series.get('name')}
                gen={(normalize_label(series['name']),normalize_label(row['label'])):row['value'] for series in table['series'] for row in series['values']}
                transposed={(b,a):value for (a,b),value in gen.items()}
                other=max((gen,transposed),key=lambda values:len(ref.keys() & values.keys()))
                shared=ref.keys() & other.keys()
                if len(shared)>=max(3,len(ref)*.5):
                    table['verification']='geometry_agreement' if all(abs(ref[key]-other[key])<=max(2*pixel['axis']['error'],abs(ref[key])*.02) for key in shared) and shared==ref.keys()==other.keys() else 'geometry_disagreement'
                    if table['verification']=='geometry_agreement':
                        table['axis']=pixel['axis']
        if table['verification']=='unverified' and len(table['series'])==1:
            points=table['series'][0]['values']
            aligned=0
            for point in points:
                labels=[row for row in lines if row['text'].strip().casefold()==point['label'].casefold()]
                for label in labels:
                    ly=(label['bbox'][1]+label['bbox'][3])/2
                    for raw in lines:
                        val=raw['text'].strip().replace(',','')
                        if re.fullmatch(r'[+-]?\d+(?:\.\d+)?%?',val) and abs((raw['bbox'][1]+raw['bbox'][3])/2-ly)<.027 and abs(float(val.rstrip('%'))-point['value'])<1e-7:
                            if val.endswith('%') and not point['unit']:
                                point['unit']='%'
                            aligned+=1;break
                    else:
                        continue
                    break
            if aligned==len(points) and aligned>=2 and len({point['unit'] for point in points})==1:
                table['verification']='ocr_agreement';table['axis']={'unit':points[0]['unit'],'error':0.0}
        items.append({'kind': 'chart_table', 'bbox': box, 'text': chart_summary(table), 'data': table, 'confidence': observed['token_confidence']})
        _note(stats, 'chart_regions')
    return items
