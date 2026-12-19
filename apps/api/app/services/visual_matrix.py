"""Matrix-specific geometric cell reconstruction with neural cell recognition."""
from __future__ import annotations

import re

import numpy as np
from PIL import Image, ImageOps

from . import visual_latex, visual_specialists, ocr


def _ink(image):
    import cv2 as cv

    rgb = np.asarray(image.convert('RGB'))
    gray = cv.cvtColor(rgb, cv.COLOR_RGB2GRAY)
    if np.median(gray) < 100:
        gray = 255-gray
    # Preserve faint antialiased teaching pen strokes; colored annotations
    # are not matrix cells on the mostly white handwritten board.
    threshold = min(205, max(130, int(np.median(gray))-35))
    return ((gray < threshold) & (np.ptp(rgb.astype(np.int16), axis=2) < 85)).astype(np.uint8)*255


def _components(mask):
    import cv2 as cv

    _, _, stats, _ = cv.connectedComponentsWithStats(mask, connectivity=8)
    return [tuple(map(int, row)) for row in stats[1:] if row[4] >= 3]


def inspect(image):
    """Find bracket/partition geometry, cluster glyphs into rows and cells."""
    mask = _ink(image)
    h, w = mask.shape
    if min(h, w) < 24 or w/h < .55 or w/h > 5.5:
        return None
    components = _components(mask)
    tall = [row for row in components if row[3] >= h*.43 and row[2] <= row[3]*.48]
    if len(tall) < 2:
        return None
    left, right = min(tall, key=lambda r:r[0]), max(tall, key=lambda r:r[0]+r[2])
    if left == right or left[0] > w*.24 or right[0]+right[2] < w*.76 or abs(left[1]-right[1]) > h*.23:
        return None
    left_center = left[0]+left[2]/2
    right_center = right[0]+right[2]/2
    mid = [row[0]+row[2]/2 for row in tall if row not in (left,right) and left_center+w*.17 < row[0] < right_center-w*.10]
    # Broken vertical augmentation separators are common in compressed video.
    projection = np.count_nonzero(mask, axis=0)
    if not mid:
        for x in range(max(0,int(left_center+w*.25)),min(w,int(right_center-w*.12))):
            if projection[max(0,x-1):min(w,x+2)].max() >= h*.34:
                mid.append(float(x))
    separator = float(np.median(mid)) if mid else None
    cleaned = mask.copy()
    for row in tall:
        x,y,bw,bh,_ = row
        # Remove only the component's stroke, not nearby entry pixels that
        # happen to lie in the bounding box of a slanted bracket.
        if row in (left,right):
            # Connected component labels allow exact deletion.
            import cv2 as cv
            _, labels, stats, _ = cv.connectedComponentsWithStats(mask, connectivity=8)
            for ident, candidate in enumerate(stats[1:],1):
                if tuple(map(int,candidate)) == row:
                    cleaned[labels==ident] = 0
        else:
            cleaned[y:y+bh,x:x+bw] = 0
    if separator is not None:
        x = int(round(separator))
        cleaned[:,max(0,x-2):min(w,x+3)] = 0
    glyphs = [row for row in _components(cleaned) if left_center-2 < row[0]+row[2]/2 < right_center+2 and row[3]<h*.40]
    main = [row for row in glyphs if row[3] >= h*.10 and row[4] >= 7]
    if len(main)<4:
        return None
    centers=[]
    for row in sorted(main,key=lambda r:r[1]+r[3]/2):
        cy=row[1]+row[3]/2
        if not centers or cy-centers[-1][-1] > max(5,h*.14):
            centers.append([cy])
        else:
            centers[-1].append(cy)
    row_centers = [float(np.median(group)) for group in centers]
    if not 2<=len(row_centers)<=6:
        return None
    clusters=[[] for _ in row_centers]
    for glyph in glyphs:
        cy=glyph[1]+glyph[3]/2
        index=min(range(len(row_centers)),key=lambda i:abs(row_centers[i]-cy))
        if abs(row_centers[index]-cy)<=max(8,h*.2):
            clusters[index].append(glyph)
    gap=max(3.5,float(np.median([r[3] for r in main]))*.43)
    rows=[]
    for group in clusters:
        cells=[]
        for x,y,bw,bh,_ in sorted(group,key=lambda r:r[0]):
            cell_gap=gap*1.8 if cells and cells[-1][3]-cells[-1][1] < h*.09 else gap
            if not cells or x-cells[-1][2] > cell_gap or (separator and cells[-1][2]<separator<x):
                cells.append([x,y,x+bw,y+bh])
            else:
                cell=cells[-1]; cell[1]=min(cell[1],y);cell[2]=max(cell[2],x+bw);cell[3]=max(cell[3],y+bh)
        rows.append(cells)
    if not 2<=len(rows[0])<=6 or any(len(row)!=len(rows[0]) for row in rows):
        return None
    for column in zip(*rows):
        if np.ptp([(cell[0]+cell[2])/2 for cell in column]) > max(10,w*.12):
            return None
    if separator is not None:
        partitions=[sum((cell[0]+cell[2])/2 < separator for cell in row) for row in rows]
        partition = partitions[0] if len(set(partitions))==1 and 0<partitions[0]<len(rows[0]) else None
    else:
        partition=None
    return {'cells':rows,'partition':partition,'mask':cleaned}


def proposals(image):
    mask = _ink(image)
    h,w = mask.shape
    brackets = sorted([row for row in _components(mask) if h*.045 <= row[3] <= h*.45 and row[2] <= row[3]*.45], key=lambda r:r[3], reverse=True)[:60]
    candidates=[]
    for left in brackets:
        for right in brackets:
            if right[0] <= left[0]+left[2]+left[3]*.45 or right[0]-left[0]>left[3]*4.8 or abs(left[1]-right[1])>max(8,left[3]*.25) or not .65<=right[3]/left[3]<=1.5:
                continue
            x0,y0=max(0,left[0]-4),max(0,min(left[1],right[1])-5)
            x1,y1=min(w,right[0]+right[2]+4),min(h,max(left[1]+left[3],right[1]+right[3])+5)
            if x1-x0<40:
                continue
            parsed=inspect(image.crop((x0,y0,x1,y1)))
            if parsed:
                candidates.append({'bbox':[x0/w,y0/h,x1/w,y1/h], 'confidence':.65, 'class':'matrix_geometry','cells':len(parsed['cells'])*len(parsed['cells'][0])})
    out=[]
    for row in sorted(candidates,key=lambda item:item['cells'],reverse=True):
        if all(visual_specialists.overlap(row['bbox'],old['bbox'])<.45 for old in out):
            out.append(row)
    return out[:5]


def recognize(image):
    structure=inspect(image)
    if not structure:
        return None
    cells=structure['cells'];mask=structure['mask'];entries=[];confidence=[]; observations=[]
    raw=image.convert('RGB')
    for row in cells:
        values=[]
        for x0,y0,x1,y1 in row:
            binary=Image.fromarray(255-mask[y0:y1,x0:x1]).convert('RGB')
            original=ImageOps.grayscale(raw.crop((x0,y0,x1,y1))).convert('RGB')
            variants=[binary,original,ImageOps.autocontrast(original)]
            votes={}
            for cell in variants:
                cell=ImageOps.expand(cell,border=(4,3,4,3),fill='white')
                cell=cell.resize((cell.width*4,cell.height*4),Image.Resampling.BICUBIC)
                observed=ocr.recognize_cell(cell)
                if observed:
                    text=observed['text'].strip().replace('−','-')
                    if re.fullmatch(r'[-+]?\d+(?:\.\d+)?|[-+]?[A-Za-z]',text):
                        votes.setdefault(text,[]).append(observed.get('confidence') or 0)
            if not votes:
                return None
            values.append(votes)
        observations.append(values)
    def numeric(value):
        return bool(re.fullmatch(r'[-+]?\d+(?:\.\d+)?',value))
    all_votes=[votes for row in observations for votes in row]
    numeric_context=sum(any(numeric(value) and max(scores)>=.8 for value,scores in votes.items()) for votes in all_votes) >= .8*len(all_votes)
    uncertain=[]
    for ri,row in enumerate(observations):
        values=[]
        for ci,votes in enumerate(row):
            text,scores=max(votes.items(),key=lambda item:(len(item[1]),sum(item[1])))
            # In an otherwise numeric matrix, a narrow handwritten stroke may
            # be read as I/l. Prefer independent high-confidence numeric OCR
            # over lower-confidence letter variants; retain the alternatives.
            if numeric_context and not numeric(text) and text in {'I','l','O','o'}:
                digits=[(value,readings) for value,readings in votes.items() if numeric(value) and max(readings)>=.8]
                if digits:
                    text,scores=max(digits,key=lambda item:max(item[1]))
            certainty=float(np.mean(scores))
            if certainty<(.55 if len(scores)>=2 else .70):
                return None
            if len(votes)>1 or certainty<.8:
                uncertain.append({'row':ri,'column':ci,'selected':text,'candidates':{value:round(float(np.mean(readings)),3) for value,readings in votes.items()}})
            values.append(text)
            confidence.append(certainty)
        entries.append(values)
    latex=r'\begin{bmatrix}'+r'\\'.join('&'.join(row) for row in entries)+r'\end{bmatrix}'
    data=visual_latex.parse(latex)
    if data.get('entries') is None:
        return None
    data.update(recognition='matrix_cell_reconstruction',model='rapidocr-cell-decoder',token_confidence=float(np.mean(confidence)),cell_confidence=[round(value,4) for value in confidence],partition=structure['partition'],uncertain_cells=uncertain)
    if structure['partition']==len(entries[0])-1:
        import sympy as sp

        matrix=sp.Matrix([[sp.Rational(value) for value in row] for row in entries]) if all(re.fullmatch(r'[-+]?\d+(?:\.\d+)?',v) for row in entries for v in row) else None
        if matrix is not None:
            rref,_=matrix.rref()
            data['augmented_rref']=[[str(v) for v in row] for row in rref.tolist()]
            data['status']='augmented_matrix'
            data.pop('inverse',None);data.pop('determinant',None)
    return data
