"""Symmetric sphere rows with larger roof-filling balls and consistent edge sizes."""
import math
import numpy as np


def fit_spheres(vertices, normals, offsets, hull_volume):
    low, high = vertices.min(axis=0), vertices.max(axis=0)
    extent = high-low
    scale = float(extent.max())
    if extent.min() < max(scale*1e-5, 1e-8) or hull_volume <= 0:
        raise ValueError('The body must have nonzero volume to create a collision hull.')
    tolerance = scale*1e-6
    lengths = np.linalg.norm(normals, axis=1)
    normals, offsets = normals/lengths[:, None], offsets/lengths
    middle_x = (low[0]+high[0])/2
    up, down = normals[:,2]>1e-8, normals[:,2]<-1e-8
    vertical = ~(up|down)

    def interval(x, y, radius):
        # Intersect both mirrored positions' height intervals. A single height
        # works for the pair even if the source body is slightly asymmetric.
        points_x = np.array([x, 2*middle_x-x])
        remaining = offsets[None,:]-points_x[:,None]*normals[None,:,0]-y*normals[None,:,1]-radius-tolerance
        if np.any(remaining[:,vertical]<0):
            return None
        top = np.min(remaining[:,up]/normals[None,up,2]) if np.any(up) else high[2]
        bottom = np.max(remaining[:,down]/normals[None,down,2]) if np.any(down) else low[2]
        return (bottom,top) if bottom<=top else None

    # Find the largest centerline sphere. Candidate rows use a common size;
    # the final fit can combine two size bands without tiny filler balls.
    probe_y = np.linspace(low[1],high[1],101)
    lower, upper = 0.0, float(extent.min()/2)
    for _ in range(18):
        radius = (lower+upper)/2
        if any(interval(middle_x,y,radius) is not None for y in probe_y):
            lower = radius
        else:
            upper = radius
    maximum = lower
    if maximum<=tolerance:
        raise ValueError('No symmetric interior sphere layout fits this body.')

    def layout(radius):
        valid = [y for y in probe_y if interval(middle_x,y,radius) is not None]
        if not valid:
            return []
        # Push the first/last rows toward the nose/tail, not just toward the
        # largest-volume central region. This directly addresses empty ends.
        a,b=low[1],valid[0]
        for _ in range(18):
            mid=(a+b)/2
            if interval(middle_x,mid,radius) is None: a=mid
            else: b=mid
        back=b
        a,b=valid[-1],high[1]
        for _ in range(18):
            mid=(a+b)/2
            if interval(middle_x,mid,radius) is None: b=mid
            else: a=mid
        front=a
        spacing=2*radius+tolerance*4
        rows=max(1,int((front-back)/spacing)+1)
        ys=np.linspace(back,front,rows) if rows>1 else [(back+front)/2]
        balls=[]
        for y in ys:
            a,b=0.0,float(extent[0]/2)
            for _ in range(18):
                mid=(a+b)/2
                if interval(middle_x+mid,y,radius) is not None: a=mid
                else: b=mid
            half_width=a
            columns=max(1,int(2*half_width/spacing)+1)
            xs=np.linspace(-half_width,half_width,columns) if columns>1 else [0.0]
            for x in xs:
                bounds=interval(middle_x+x,y,radius)
                if bounds is None:
                    return []
                balls.append((np.array([middle_x+x,y,sum(bounds)/2]),radius))
        return balls

    best=None
    layouts=[]
    baseline=None
    # Prefer the largest common size that reaches both ends with a useful row
    # count. Smaller sizes are tried only to improve coverage of a narrow nose.
    for fraction in np.linspace(.95,.40,23):
        radius=maximum*float(fraction)
        balls=layout(radius)
        if not balls or len(balls)>128:
            continue
        back=min(center[1]-r for center,r in balls)
        front=max(center[1]+r for center,r in balls)
        end_gap=max(back-low[1],high[1]-front)/extent[1]
        reach=(front-back)/extent[1]
        layouts.append((radius,balls,reach,end_gap))
        score=(min(reach,.94), min(len(balls),8), radius)
        if best is None or score>best[0]:
            best=(score,balls)
        if baseline is None and end_gap<=.06 and reach>=.90 and len(balls)>=8:
            baseline=balls
    if best is None:
        raise ValueError('This body needs a manually arranged sphere layout.')
    balls=baseline or best[1]

    def measure(items):
        reach=(max(c[1]+r for c,r in items)-min(c[1]-r for c,r in items))/extent[1]
        height=(max(c[2]+r for c,r in items)-min(c[2]-r for c,r in items))/extent[2]
        volume=sum(4*math.pi/3*r**3 for c,r in items)
        return reach,height,volume

    base_reach,base_height,base_volume=measure(balls)
    best_score=(min(base_height,.95),min(base_reach,.94),base_volume,-len(balls))
    # A uniform size is limited by the low nose and tail. Instead, reserve the
    # taller middle for large standard-size balls, and add mirrored edge rows
    # from one smaller size band. Never add tiny filler balls or intersections.
    for large_radius,core,_,_ in layouts:
        if measure(core)[1]<base_height+.04:
            continue
        for edge_radius,edges,edge_reach,edge_gap in layouts:
            if not .575<=edge_radius/large_radius<=.90 or edge_reach<base_reach-.01 or edge_gap>.07:
                continue
            combined=list(core)
            groups={}
            for center,radius in edges:
                key=(round(float(center[1]),10),round(abs(float(center[0]-middle_x)),10))
                groups.setdefault(key,[]).append((center,radius))
            # Place complete symmetric groups, with the end rows first.
            ordered=sorted(groups.values(),key=lambda group: (
                -abs(group[0][0][1]-(low[1]+high[1])/2),
                -abs(group[0][0][0]-middle_x)))
            for group in ordered:
                if all(np.linalg.norm(c-other)>=r+other_r+tolerance
                       for c,r in group for other,other_r in combined):
                    combined.extend(group)
            reach,height,volume=measure(combined)
            if reach<base_reach-.01:
                continue
            score=(min(height,.95),min(reach,.94),volume,-len(combined))
            if score>best_score:
                balls,best_score=combined,score
    volume=measure(balls)[2]
    return balls,float(volume/hull_volume)
