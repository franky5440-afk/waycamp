"""旅人營地與夜晚小鎮的美術圖層（原創場景，全部由程式建模，沒有外部素材）。

用法：art/build.sh（會平行跑四個部分、裁切、轉 webp、寫 scene.json）
單獨跑：Blender -b --factory-startup -P art/render_assets.py -- <輸出資料夾> <bg|fire|people|town> [day|dusk|night|midnight]
"""
import json, math, random, sys
import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

OUT, PART, *_tone = sys.argv[sys.argv.index("--") + 1:]
TONE = _tone[0] if _tone else "dusk"
# 四種天色。sky 由地平線到天頂；key/fill/rim/back 是各盞燈的倍率（黃昏＝1）；window＝城鎮窗戶（顏色, 亮度）
T = {
    "day": dict(sky=["#d3f0fb","#8fd6f7","#45b0f0","#1c86dd","#0d62c0"], stars=0, cloud=("#ffffff",.95), hills=("#5f9fb8","#3f8a63"), world=("#a9cdf2",.5),
                key=("#fff0d0",3.0), fill=(.2,.3), back=3.6, front="#ffeecb", fire=.35, tent=0, window=("#50627f",.05)),
    "dusk": dict(sky=["#f0a35c","#c96f5e","#84497a","#3c3170","#161a45"], stars=3, cloud=("#9a5c7c",.35), hills=("#5a3f70","#352d5c"), world=("#59609c",.42),
                 key=("#8fa6ff",1.1), fill=(1,1), back=1, fire=1, tent=1, window=("#ffc061",5)),
    "night": dict(sky=["#40549a","#2f4084","#1f2c66","#131b48","#090e2a"], stars=4, cloud=("#39457a",.3), hills=("#2a3566","#1b234c"), world=("#3f52a0",.34),
                  key=("#8fb0ff",1.0), fill=(.6,.7), back=.45, fire=1, tent=1, window=("#ffc061",5)),
    "midnight": dict(sky=["#1d2a5c","#16204a","#0f1739","#090f28","#050817"], stars=7, cloud=("#1a2348",.25), hills=("#141c40","#0d132e"), world=("#4058a8",.42),
                     key=("#8fabff",1.0), fill=(.35,.5), back=.35, front="#8098e0", fire=1, tent=0, window=("#141a30",.05)),
}[TONE if PART != "town" else "dusk"]
random.seed(11)
bpy.ops.wm.read_factory_settings(use_empty=True)
S = bpy.context.scene; mats = {}
def lin(h, a=1):
    v=[int(h[i:i+2],16)/255 for i in (1,3,5)]
    return tuple(c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4 for c in v)+(a,)
def nodes(m):
    m.use_nodes=True; return m.node_tree
def mat(h, rough=.8, emit=0, metal=0):
    k=(h,rough,emit,metal)
    if k in mats: return mats[k]
    m=bpy.data.materials.new(h); b=nodes(m).nodes["Principled BSDF"].inputs
    b["Base Color"].default_value=lin(h); b["Roughness"].default_value=rough; b["Metallic"].default_value=metal
    if emit: b["Emission Color"].default_value=lin(h); b["Emission Strength"].default_value=emit; b["Base Color"].default_value=(0,0,0,1) if emit>=1.4 else lin(h)
    mats[k]=m; return m
def noisy(a,b,scale,bump=.3):
    m=bpy.data.materials.new("n"); t=nodes(m); n=t.nodes; p=n["Principled BSDF"]; p.inputs["Roughness"].default_value=.95
    z=n.new("ShaderNodeTexNoise"); z.inputs["Scale"].default_value=scale; z.inputs["Detail"].default_value=6
    r=n.new("ShaderNodeValToRGB"); r.color_ramp.elements[0].position=.38; r.color_ramp.elements[1].position=.64
    r.color_ramp.elements[0].color=lin(a); r.color_ramp.elements[1].color=lin(b)
    u=n.new("ShaderNodeBump"); u.inputs["Strength"].default_value=bump
    g=n.new("ShaderNodeTexCoord"); t.links.new(g.outputs["Object"],z.inputs["Vector"])
    t.links.new(z.outputs[0],r.inputs[0]); t.links.new(r.outputs[0],p.inputs["Base Color"]); t.links.new(z.outputs[0],u.inputs["Height"]); t.links.new(u.outputs[0],p.inputs["Normal"]); return m
cur=None
def reg(m, smooth=True, bevel=0):
    o=bpy.context.object; o.data.materials.append(m if not isinstance(m,str) else mat(m))
    if smooth:
        for p in o.data.polygons: p.use_smooth=True
    if bevel:
        b=o.modifiers.new("b","BEVEL"); b.width=bevel; b.segments=3; o.modifiers.new("w","WEIGHTED_NORMAL")
    if cur is not None: o.parent=cur
    return o
def ball(r,l,m,s=(1,1,1),rot=(0,0,0)):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=28,ring_count=18,radius=r,location=l,rotation=rot); o=reg(m); o.scale=s; return o
def cone(r1,r2,h,l,m,rot=(0,0,0),v=24,s=(1,1,1),smooth=True):
    bpy.ops.mesh.primitive_cone_add(vertices=v,radius1=r1,radius2=r2,depth=h,location=l,rotation=rot); o=reg(m,smooth); o.scale=s
    if smooth:
        e=o.modifiers.new("e","EDGE_SPLIT"); e.split_angle=.9
    return o
def box(s,l,m,rot=(0,0,0),bevel=.03):
    bpy.ops.mesh.primitive_cube_add(size=1,location=l,rotation=rot); o=bpy.context.object; o.scale=s
    bpy.ops.object.transform_apply(location=False,rotation=False,scale=True); return reg(m,True,bevel)
def mesh(v,f,m,l=(0,0,0),rot=(0,0,0),bevel=0):
    d=bpy.data.meshes.new("m"); d.from_pydata(v,[],f); d.update(); o=bpy.data.objects.new("m",d); S.collection.objects.link(o)
    bpy.context.view_layer.objects.active=o; o.location=l; o.rotation_euler=rot; return reg(m,False,bevel)
def limb(a,b,r1,r2,m):
    a,b=Vector(a),Vector(b); d=b-a; o=cone(r1,r2,d.length,(a+b)/2,m); o.rotation_euler=d.to_track_quat('Z','Y').to_euler(); return o
def light(kind,l,e,c,size=.3,rot=(0,0,0)):
    d=bpy.data.lights.new("l",kind); d.energy=e; d.color=lin(c)[:3]
    if kind=="POINT": d.shadow_soft_size=size
    if kind=="SUN": d.angle=size
    if kind=="AREA": d.size=size
    o=bpy.data.objects.new("l",d); o.location=l; o.rotation_euler=rot; S.collection.objects.link(o); return o
LAYER={}
def mark(name):
    """把上次標記之後新增的物件歸到同一層，算圖時整層開關。"""
    known={o for v in LAYER.values() for o in v}
    LAYER.setdefault(name,[]).extend(o for o in bpy.data.objects if o not in known and o.type=="MESH")
# 天空
bpy.ops.mesh.primitive_plane_add(size=1,location=(0,95,18 if PART!="town" else 8),rotation=(math.pi/2,0,0)); o=bpy.context.object; o.scale=(170,62,1)
m=bpy.data.materials.new("sky"); t=nodes(m); n=t.nodes; n.clear(); c=n.new("ShaderNodeTexCoord"); s=n.new("ShaderNodeSeparateXYZ"); r=n.new("ShaderNodeValToRGB"); e=n.new("ShaderNodeEmission"); q=n.new("ShaderNodeOutputMaterial")
for i,(p,h) in enumerate(zip((.24,.31,.40,.53,.74),T["sky"])):
    el=r.color_ramp.elements[i] if i<2 else r.color_ramp.elements.new(p); el.position=p; el.color=lin(h)
t.links.new(c.outputs["Generated"],s.inputs[0]); t.links.new(s.outputs["Y"],r.inputs[0]); t.links.new(r.outputs[0],e.inputs[0]); t.links.new(e.outputs[0],q.inputs[0]); o.data.materials.append(m)
for i in range(110):
    x,z=random.uniform(-44,44),random.uniform(6,18); q=random.choice([.035,.05,.09])
    if T["stars"]: ball(q,(x,90,z),mat("#fff3d6",1,T["stars"]))
if PART!="town":
    # 雲、山
    for x,z,w in [(-26,9.5,9),(20,11,11),(34,8,7),(-8,7.4,6)]:
        for k in range(5): ball(1,(x+(k-2)*w*.32,80+k*.3,z+random.uniform(-.2,.2)),mat(T["cloud"][0],1,T["cloud"][1]),(w*.3,1,.42+.2*(k==2)))
mark("sky")
for y,h,cc,seed in [(74,9,T["hills"][0],1),(56,6,T["hills"][1],5)]:
    random.seed(seed); v=[];f=[];N=60
    for i in range(N+1):
        x=-60+120*i/N; z=h*(.45+.3*math.sin(i*.33+seed)+.2*math.sin(i*.81)+.12*random.random()); v+=[(x,0,-3),(x,0,z)]
        if i: f.append((2*i-2,2*i,2*i+1,2*i-1))
    mesh(v,f,mat(cc,1,.25),(0,y,0))
random.seed(4)

JOBS="scholar warrior hunter cleric merchant thief apothecary dancer".split()
CAMS={"near":(13.2,2.17),"mid":(16.0,2.25),"far":(19.4,2.55)}
PW,PH=372,204   # 畫面大小（pt）；算圖用 4 倍，輸出 2 倍
R=S.render; R.engine="BLENDER_EEVEE"
S.view_settings.view_transform="AgX"; S.view_settings.look="AgX - Medium High Contrast"; S.view_settings.exposure=.35
cd=bpy.data.cameras.new("c"); cam=bpy.data.objects.new("c",cd); S.collection.objects.link(cam); S.camera=cam; cd.clip_end=300
def aim(name, scale):
    D,z=CAMS[name]; cam.location=(-.3,-D,2.9); cam.rotation_euler=(Vector((-.3,0,z))-cam.location).to_track_quat('-Z','Y').to_euler(); cd.lens=46
    R.resolution_x,R.resolution_y=PW*scale,PH*scale; bpy.context.view_layer.update()
def to_screen(p):
    q=world_to_camera_view(S,cam,Vector(p)); return q.x*PW, (1-q.y)*PH, PW*cd.lens/36/q.z   # x、y、每單位幾 pt
def boxat(x,y,hw,lo,hi):
    a,b,u=to_screen((x,y,0)); return [round(v,2) for v in (a-hw*u,b-hi*u,2*hw*u,(hi-lo)*u)]
def shot(name):
    R.filepath=f"{OUT}/{name}.png"; bpy.ops.render.render(write_still=True)
def show(*names):
    for k,v in LAYER.items():
        for o in v: o.hide_render=k not in names
PERSON=(1.0,-.15,2.85); FIRE=(1.1,-.15,4.35)
RIGHT=[1.25,2.65,4.05,5.45]; LEFT=[-1.9,-3.3,-4.7,-6.1]
def depth(x): return -.1+.16*max(0,abs(x+.35)-1.6)
if PART!="town":
    # 地面
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=140,y_subdivisions=140,size=80,location=(0,28,0)); o=bpy.context.object
    for v in o.data.vertices:
        d=math.hypot(v.co.x,v.co.y+28); v.co.z=(.10*math.sin(v.co.x*1.3+v.co.y)+.07*math.sin(v.co.y*2.1))*min(1,max(0,(d-3)/4))-.02
    reg(noisy("#2a3a30","#4d5a3a",1.6,.5))
    cone(3.9,3.5,.06,(-.2,.1,.0),noisy("#5d4634","#84654a",3,.6),s=(1.72,.8,1))
    G=[mat(h,.9) for h in("#3f5a37","#557043","#2f4a35","#6f7d45")]
    gv=[[] for _ in G]
    for i in range(2600):
        x,y=random.uniform(-12,12),random.uniform(-8,9)
        if (x/6.6)**2+(y/2.9)**2<1.05: continue
        k=random.randrange(len(G)); c,q=math.cos(t:=random.uniform(-.7,.7)),math.sin(t)
        for px,py,pz in ((-.03,0,0),(.03,0,0),(random.uniform(-.12,.12),random.uniform(-.08,.05),random.uniform(.14,.42))): gv[k].append((x+px*c-py*q,y+px*q+py*c,pz))
    for k,v in enumerate(gv): mesh(v,[(i,i+1,i+2) for i in range(0,len(v),3)],G[k])
    for i in range(60):
        x,y=random.uniform(-9,9),random.uniform(-6,5)
        if abs(x)<1 and abs(y)<1: continue
        ball(random.uniform(.05,.17),(x,y,.03),noisy("#6f6a72","#928b8c",5) if i<3 else mat(random.choice(["#77727a","#8d8789","#5f5c69"]),.95),(1.3,1,.6),(0,0,random.random()*3))
    for i in range(26):
        x,y=random.choice([-1,1])*random.uniform(6.6,9),random.uniform(-3,3); cc=random.choice(["#e9d8f2","#f3c76a","#d9839a"])
        limb((x,y,0),(x,y,.3),.012,.01,G[1]); ball(.055,(x,y,.32),mat(cc,.7),(1,1,.6))
    # 小鎮
    W=mat(T["window"][0],.3 if TONE in ("day","midnight") else 1,T["window"][1])
    def house(x,y,w,h,wall,rf,tower=False):
        box((w,w*.9,h),(x,y,h/2),wall,bevel=.04); a=w*.62
        if tower: cone(a*1.15,0,w*1.5,(x,y,h+w*.75),rf,(0,0,math.pi/4),4,smooth=False)
        else: mesh([(-a,-a,0),(a,-a,0),(a,a,0),(-a,a,0),(0,-a,w*.75),(0,a,w*.75)],[(0,1,4),(1,2,5,4),(2,3,5),(3,0,4,5)],rf,(x,y,h))
        for zz in range(1,int(h/1.05)+1):
            for sx in((-.24,.24) if w>1.6 else (0,)):
                if random.random()<.75: box((.26,.05,.42),(x+sx*w,y-w*.45-.02,zz*1.0-.1),W,bevel=0); box((.36,.04,.06),(x+sx*w,y-w*.45-.05,zz-.36),"#4a3440",bevel=0)
        for sx in(-1,1): box((.09,.06,h),(x+sx*w*.46,y-w*.45,h/2),"#4a3440",bevel=0)
    for x,y,w,h,tw in [(-11.6,17,2.6,3,0),(-8.8,18,2.2,4,0),(-6.6,20,1.7,6.2,1),(-4.7,18.5,2.2,2.6,0),(5.4,19,2.3,2.8,0),(7.6,20.5,1.9,7,1),(9.8,18,2.6,3.6,0),(12.2,17,2.4,2.7,0),(-13.8,19,2,5,1)]:
        house(x,y,w,h,random.choice(["#8d7a80","#a08a7c","#7c7390"]),random.choice(["#6b3547","#3f4a7c","#59405f"]),tw)
    # 松樹
    def pine(x,y,h):
        cone(.13*h/3,.08,h*.4,(x,y,h*.2),"#4a3329")
        for k in range(5):
            t=k/5; cone(h*.30*(1-t*.8),.02,h*.34,(x,y,h*(.32+t*.62)),mat(["#1f3d38","#28493d"][k%2],.95),(0,0,k),9,smooth=False)
    for x,y,h in[(-6.6,4.6,5.2),(-8,6.5,6),(-5.3,8.5,4.4),(6.7,4.4,5.4),(8.2,7,6.2),(5.6,9,4.2),(-9.6,3,4.6),(9.8,3.6,5),(-11.5,6,6.4),(12,6.5,6.6),(-13.5,4,5),(14,3.5,5.4)]: pine(x,y,h)
    # 帳篷
    cur=None; tx,ty=-5.4,4.6; cl=mat("#a8875f",.95); a,b,h=1.35,1.2,2.1
    mesh([(-a,-b,0),(0,-b,h),(0,b,h),(-a,b,0),(a,-b,0),(a,b,0)],[(0,1,2,3),(1,4,5,2),(3,2,5)],cl,(tx,ty,0),(0,0,.35))
    mesh([(-a*.95,-b+.12,0),(a*.95,-b+.12,0),(0,-b+.12,h*.95)],[(0,1,2)],mat("#e79a4a" if T["tent"] else "#6e5236",1,.9*T["tent"]),(tx,ty,0),(0,0,.35))
    mesh([(-a,-b-.01,0),(-.28,-b-.01,0),(0,-b-.01,h)],[(0,1,2)],mat("#c2a074",.95),(tx,ty,0),(0,0,.35)); mesh([(.28,-b-.01,0),(a,-b-.01,0),(0,-b-.01,h)],[(0,1,2)],mat("#c2a074",.95),(tx,ty,0),(0,0,.35))
    if T["tent"]: light("POINT",(tx+.2,ty-1.6,.8),25,"#ffb060",.4)
    # 營火：火焰高度＝剩餘額度
    fx,fy=-.35,-.1
    mark("ground")
    for k in range(11):
        a=k/11*math.tau; ball(.17,(fx+.72*math.cos(a),fy+.62*math.sin(a),.07),mat(["#6d6870","#8a8386"][k%2],.95),(1.15,1,.8),(0,0,a))
    for k in range(5):
        a=k/5*math.tau+.3; limb((fx+.5*math.cos(a),fy+.45*math.sin(a),.08),(fx-.05*math.cos(a),fy,.42),.075,.06,"#4b2f22")
    for k in range(9): ball(.09,(fx+random.uniform(-.3,.3),fy+random.uniform(-.25,.25),.09),mat("#ff5a1f",1,4))
    mark("pit")
    def flame(x,y,w,h,m,ph):
        v=[];f=[];N=12;K=14; h*=1+.07*math.sin(ph+x*11)
        for j in range(K+1):
            t=j/K; rr=w*(math.sin(math.pi*min(1,(t*.86+.14))**.75))*(1-t*.35) if j<K else .001; ox=.12*h*math.sin(t*3.6+x*9+ph)*t
            for i in range(N): q=i/N*math.tau; v.append((ox+rr*math.cos(q),rr*math.sin(q)*.6,t*h))
            if j:
                for i in range(N): f.append(((j-1)*N+i,(j-1)*N+(i+1)%N,j*N+(i+1)%N,j*N+i))
        o=mesh(v,f,m,(x,y,.12))
        for p in o.data.polygons: p.use_smooth=True
    def fire(left,frame):
        H=.55+1.6*left; ph=frame/4*math.tau; rnd=random.Random(frame*7+1)
        F=[mat("#f03a06",1,1.45),mat("#ff8412",1,1.5),mat("#ffcf4a",1,1.7)]
        for dx,dy,w,h,m in ((0,.06,.36,1,0),(-.24,.04,.2,.66,0),(.25,.02,.2,.58,0),(.02,-.14,.25,.72,1),(-.02,-.3,.15,.42,2)): flame(fx+dx,fy+dy,w,H*h,F[m],ph)
        for k in range(int(6+18*left)): ball(rnd.uniform(.014,.028),(fx+rnd.uniform(-.85,.85),fy+rnd.uniform(-.4,.4),H+rnd.uniform(-.2,1.9)),mat("#ffb347",1,6))
    light("POINT",(fx,fy-.25,1.2),460*T["fire"],"#ff9a4a",.35)
    for x,y,r in[(-7.6,-1.2,.35),(7.0,-1.2,-.35)]:
        limb((x-.6*math.cos(r),y-.6*math.sin(r),.2),(x+.6*math.cos(r),y+.6*math.sin(r),.2),.2,.19,noisy("#5b3b28","#7a5236",6))
        for sg in(-1,1): ball(.17,(x+sg*.6*math.cos(r),y+sg*.6*math.sin(r),.2),"#c99b67",(.25,1,1),(0,0,r))
    # 人物
    SK,GO=mat("#f1c49c",.6),mat("#d8a94a",.35,0,.6)
    def person(kind,x,y,turn):
        global cur
        SK=mat("#c98d66" if kind=="dancer" else "#f1c49c",.6); cur=bpy.data.objects.new(kind,None); S.collection.objects.link(cur)
        P=dict(scholar=("#2b3f7e","#1c2238","#6b4530"),warrior=("#a32c35","#4a4350","#c9ccd6"),hunter=("#4d7a45","#5a4030","#d9b26a"),merchant=("#2c8a86","#5b4638","#a8492c"),thief=("#35304d","#29263a","#b9bccb"),cleric=("#efe9dc","#d8cdb8","#ecd9a0"),apothecary=("#e9dcc0","#5c4a38","#3f6650"),dancer=("#b8283c","#7e1c30","#262030"))[kind]; coat,leg,hair=mat(P[0],.85),mat(P[1],.9),mat(P[2],.55)
        for s in(-1,1):
            limb((s*.14,0,.62),(s*.15,0,.2),.125,.105,leg); ball(.15,(s*.155,-.05,.11),"#5a3826",(.9,1.35,.72)); cone(.14,.15,.16,(s*.15,0,.26),"#6e4630")
        cone(.40,.25,.72,(0,0,.92),coat,s=(1,.78,1)); ball(.27,(0,0,1.24),coat,(1.05,.8,.62))
        bpy.ops.mesh.primitive_torus_add(major_radius=.305,minor_radius=.035,location=(0,0,.86)); q=reg("#6b4327"); q.scale=(1,.8,1); box((.11,.05,.1),(0,-.255,.86),GO)
        ball(.40,(0,-.01,1.72),SK,(1,.92,.95))
        for s in(-1,1):
            ball(.052,(s*.145,-.355,1.70),mat("#2a1c22",.25),(.85,.5,1.35)); ball(.017,(s*.145+.018,-.386,1.735),mat("#ffffff",1,1.5)); ball(.06,(s*.245,-.30,1.59),mat("#ec9c86",.8),(1,.4,.55)); ball(.075,(s*.39,.0,1.69),SK,(.5,.8,1))
            limb((s*.095,-.385,1.832),(s*.205,-.345,1.836),.016,.012,"#5b4038" if kind!="warrior" else "#8f929e")
        ball(.018,(0,-.39,1.635),"#dd9f7c"); [limb((q*.055,-.366,1.568),(q*.0,-.376,1.548),.011,.011,mat("#8a4a40")) for q in(-1,1)]
        # 頭髮：後腦殼＋一撮一撮
        ball(.445,(0,.085,1.79),hair,(1.0,.93,.95))
        ln={"scholar":.26,"warrior":.30}.get(kind,.27); hr=random.Random(kind)
        for i,a in enumerate((-1.05,-.7,-.35,0,.35,.7,1.05)):
            X=.36*math.sin(a); Y=-.36*math.cos(a)*.92; o=limb((X*.72,Y*.62,2.12),(X*1.12+(.05 if kind!="warrior" else -.04),Y*1.10,2.10-ln+hr.uniform(-.06,.09)),.135,.015,hair)
        if kind=="scholar":
            limb((-.12,-.12,2.16),(.36,-.22,1.98),.16,.05,hair); limb((.05,.36,1.75),(.10,.46,1.30),.12,.03,hair); ball(.06,(.055,.40,1.66),GO)
            for s in(-1,1):
                bpy.ops.mesh.primitive_torus_add(major_segments=4,major_radius=.128,minor_radius=.013,location=(s*.145,-.405,1.70),rotation=(math.pi/2,math.pi/4,0)); reg(GO,False); limb((s*.24,-.39,1.71),(s*.40,-.05,1.73),.011,.011,GO)
            limb((-.05,-.415,1.71),(.05,-.415,1.71),.011,.011,GO)
            for s in(-1,1): limb((s*.09,-.235,1.24),(s*.13,-.325,.60),.02,.022,GO); limb((s*.27,-.02,1.25),(s*.33,-.22,1.0),.115,.10,coat); limb((s*.33,-.22,1.0),(s*.17,-.42,1.04),.10,.105,coat); ball(.075,(s*.15,-.46,1.03),SK)
            for s in(-1,1): box((.25,.03,.32),(s*.125,-.50,1.13),"#7a3d2c",(-.5,0,s*-.22),.01); box((.225,.05,.29),(s*.12,-.525,1.145),"#f4e8cb",(-.5,0,s*-.22),.01)
            cone(.47,.29,.8,(0,.07,.83),coat,s=(1,.75,1)); box((.2,.05,.26),(0,-.25,1.25),"#f1ead9",bevel=.02)
        if kind=="warrior":
            for s in(-1,1):
                limb((s*.19,.12,2.0),(s*.36,.12,1.36),.17,.05,hair); ball(.19,(s*.33,0,1.29),mat("#8c919f",.3,0,.85),(1.05,1,.8)); bpy.ops.mesh.primitive_torus_add(major_radius=.17,minor_radius=.022,location=(s*.34,0,1.235)); reg(GO)
                limb((s*.36,-.02,1.2),(s*.37,-.17,.98),.10,.09,mat("#5c5866")); limb((s*.37,-.17,.98),(s*.06,-.40,.98),.095,.10,mat("#8c919f",.3,0,.85)); ball(.085,(s*.035,-.43,.98),"#5a3826")
            steel=mat("#cfd6e6",.18,0,.9); box((.13,.035,.86),(0,-.45,.46),steel,bevel=.012); box((.03,.045,.8),(0,-.455,.47),"#8d96ab",bevel=0); box((.42,.07,.07),(0,-.45,.91),GO); limb((0,-.45,.93),(0,-.45,1.16),.032,.032,"#5a3826"); ball(.055,(0,-.45,1.19),GO)
            box((.26,.03,.5),(0,-.29,.72),"#8a2430",(.1,0,0),.01); box((.03,.035,.5),(0,-.305,.72),GO,(.1,0,0),0)
            cone(.50,.25,1.0,(0,.17,.76),mat("#6d1f2b",.95),s=(1,.6,1)); cone(.25,.2,.14,(0,0,1.40),mat("#b8adb0",.95),s=(1.1,.9,1))
        if kind=="hunter":
            for s in(-1,1): limb((s*.27,0,1.24),(s*.36,-.08,.96),.11,.09,mat("#e6d8b8")); limb((s*.36,-.08,.96),(s*.31,-.30,.86),.085,.08,"#6e4630"); ball(.075,(s*.30,-.34,.86),SK)
            cone(.44,.23,.52,(0,.03,1.12),mat("#3c6339",.95),s=(1.05,.85,1))
            for i in range(14): a=i/14*math.tau; ball(.095,(.27*math.cos(a),.22*math.sin(a)+.02,1.37),mat("#cdb999",1))
            limb((.05,.33,1.95),(.16,.46,1.35),.13,.02,hair); limb((-.30,.14,1.98),(-.40,.02,1.45),.1,.02,hair); limb((.30,.14,1.98),(.40,.02,1.45),.1,.02,hair)
            bw=lambda a:(-.62+.95*(a+1.2)/2.4+.30*math.cos(a)*.7,.40,.72+1.35*(a+1.2)/2.4+.0*a-.34*math.cos(a)*.7)
            pts=[bw(-1.2+i*.2) for i in range(13)]
            for p,q in zip(pts,pts[1:]): limb(p,q,.036,.036,"#a0673a")
            limb(pts[0],pts[-1],.008,.008,"#efe6cf")
            limb((-.22,.30,1.0),(-.34,.32,1.62),.10,.12,"#6e4630")
            for k in range(4): limb((-.34+.05*k-.07,.32,1.6),(-.37+.05*k-.07,.33,1.86),.012,.012,"#d8c39a"); ball(.03,(-.375+.05*k-.07,.33,1.85),"#c4473c",(.5,1,1.6))
            ball(.03,(.33,-.30,1.95),"#4f9f8f",(.6,.6,3),(0,.5,0))
        def arm(s,el,ha,m,m2=None): limb((s*.26,0,1.25),el,.11,.095,m); limb(el,ha,.092,.085,m2 or m); ball(.075,ha,SK)
        if kind=="merchant":
            cone(.46,.28,.62,(0,.03,.90),coat,s=(1,.78,1)); arm(-1,(-.37,-.06,.98),(-.32,-.34,.95),coat); arm(1,(.38,-.08,1.0),(.36,-.38,1.10),coat)
            for k in range(3): ball(.03,(0,-.285-.02*k,1.18-.13*k),GO)
            limb((-.27,-.2,1.32),(.30,-.27,.80),.028,.028,"#6e4630"); box((.26,.14,.24),(.40,-.10,.74),"#8a5a35",bevel=.04)
            limb((.36,-.42,1.12),(.36,-.42,1.42),.014,.014,GO); limb((.18,-.42,1.40),(.54,-.42,1.40),.013,.013,GO)
            for q in(.18,.54): limb((q,-.42,1.40),(q,-.42,1.22),.004,.004,GO); cone(.03,.085,.045,(q,-.42,1.21),GO)
            cp=mat("#23706d",.9); ball(.44,(0,.05,1.93),cp,(1.06,1.0,.62)); cone(.50,.46,.06,(0,0,1.95),cp,(math.radians(-8),0,0),s=(1.05,1,1)); limb((.36,.0,2.02),(.52,.18,2.50),.05,.008,"#f1e7d0")
            for k in range(5): ball(.10-.008*k,(-.33-.02*k,-.12-.02*k,1.50-.12*k),hair,(1,1,.85))
        if kind=="thief":
            hd=mat("#3a3358",.95); ball(.50,(0,.09,1.80),hd,(1.0,.92,1.0)); cone(.12,.0,.34,(0,.42,2.10),hd,(math.radians(-60),0,0))
            bpy.ops.mesh.primitive_torus_add(major_radius=.405,minor_radius=.055,location=(0,-.17,1.76),rotation=(math.radians(82),0,0)); reg("#7a56b8")
            cone(.54,.24,.95,(0,.10,.86),hd,s=(1,.74,1)); ball(.30,(0,-.07,1.42),mat("#8a4fb0",.95),(1.15,1.05,.52)); limb((.2,.2,1.42),(.46,.34,.95),.09,.05,"#8a4fb0")
            arm(-1,(-.36,-.12,1.0),(-.27,-.40,.95),coat); arm(1,(.37,-.12,1.0),(.32,-.40,.92),coat)
            limb((.32,-.43,.90),(.32,-.45,1.03),.03,.03,"#5a3826"); box((.13,.04,.03),(.32,-.45,1.04),GO,bevel=0); cone(.05,.004,.36,(.32,-.45,1.24),mat("#cfd6e6",.2,0,.9),s=(1,.4,1))
        if kind=="cleric":
            rb=mat("#efe9dc",.9); cone(.50,.26,1.02,(0,.0,.72),rb,s=(1,.8,1)); cone(.507,.49,.07,(0,0,.27),GO,s=(1,.8,1)); box((.10,.03,.62),(0,-.335,.80),GO,(.22,0,0),0)
            ball(.475,(0,.11,1.82),rb,(1.02,.9,1.0)); bpy.ops.mesh.primitive_torus_add(major_radius=.41,minor_radius=.032,location=(0,-.12,1.78),rotation=(math.radians(82),0,0)); reg(GO)
            for s in(-1,1): limb((s*.33,-.18,1.85),(s*.33,-.22,1.10),.095,.035,hair)
            arm(-1,(-.36,-.08,1.0),(-.12,-.38,1.02),rb); arm(1,(.39,-.10,1.02),(.46,-.36,1.08),rb)
            limb((.47,-.40,.03),(.47,-.40,2.0),.026,.026,"#b9bccb"); bpy.ops.mesh.primitive_torus_add(major_radius=.12,minor_radius=.022,location=(.47,-.40,2.12),rotation=(math.pi/2,0,0)); reg(GO); ball(.066,(.47,-.40,2.12),mat("#ffd98a",1,3)); light("POINT",(.47,-.7,2.12),9,"#ffd08a",.1).parent=cur
        if kind=="apothecary":
            vs=mat("#6d7a3c",.9); cone(.37,.28,.50,(0,0,1.08),vs,s=(1,.82,1)); box((.13,.03,.44),(0,-.29,1.10),"#e9dcc0",(.12,0,0),.01)
            arm(-1,(-.36,-.12,1.0),(-.16,-.40,1.0),coat); arm(1,(.36,-.12,1.02),(.15,-.42,1.12),coat)
            cone(.09,.135,.16,(-.05,-.46,1.0),mat("#b9b2ab",.7)); limb((-.02,-.46,1.05),(.12,-.45,1.26),.03,.022,"#d9d2c8")
            for k,c in enumerate(("#58c2a4","#e2738a","#e9b64a","#6fa2e0")): X=-.24+.16*k; cone(.042,.042,.13,(X,-.30+abs(X)*.25,.80),mat(c,.2,.5)); ball(.026,(X,-.30+abs(X)*.25,.88),"#8a5a35")
            for a in(-.7,-.1,.5): limb((.2*math.sin(a),.05,2.1),(.40*math.sin(a+.4),.02,2.27),.12,.02,hair)
        if kind=="dancer":
            sk=mat("#c98d66",.6); cone(.56,.24,.72,(0,0,.62),coat,s=(1,.82,1)); cone(.565,.55,.05,(0,0,.30),GO,s=(1,.82,1))
            limb((-.26,0,1.25),(-.40,-.10,1.02),.085,.07,sk); limb((-.40,-.10,1.02),(-.24,-.36,.98),.07,.06,sk); ball(.07,(-.22,-.39,.98),sk)
            limb((.26,0,1.27),(.50,-.10,1.28),.085,.07,sk); limb((.50,-.10,1.28),(.58,-.20,1.60),.07,.055,sk); ball(.07,(.59,-.21,1.66),sk)
            for p in((-.30,-.27,.99),(.555,-.17,1.50)): ball(.078,p,GO,(1.05,1.05,.4))
            limb((.10,.32,1.95),(.12,.42,.95),.24,.05,hair); vl=mat("#d8465a",.7); ball(.468,(0,.10,1.88),vl,(1.02,.93,.86)); limb((-.30,.26,1.9),(-.52,.34,.72),.14,.20,vl); limb((.30,.26,1.9),(.50,.36,.80),.14,.18,vl)
            for k in range(7): a=-1.0+k/3; ball(.026,(.42*math.sin(a),-.40*math.cos(a)+.0,2.03),GO)
            ball(.04,(0,-.41,2.0),mat("#5fd0c0",.2,.8)); box((.40,.03,.10),(0,-.27,1.25),GO,bevel=.02)
        cur.location=(x,y,0); cur.rotation_euler=(0,0,turn); cur.scale=(1.08,)*3; cur=None
    def sprite(f,x,y,flip):
        bpy.ops.mesh.primitive_plane_add(size=1,location=(x,y,1.3),rotation=(math.pi/2,0,0)); o=bpy.context.object; o.scale=(-1.95 if flip else 1.95,2.6,1)
        m=bpy.data.materials.new(f); t=nodes(m); b=t.nodes["Principled BSDF"]; i=t.nodes.new("ShaderNodeTexImage"); i.image=bpy.data.images.load(rest[0]+"/"+f); i.interpolation="Closest"
        t.links.new(i.outputs[0],b.inputs["Base Color"]); t.links.new(i.outputs[1],b.inputs["Alpha"]); t.links.new(i.outputs[0],b.inputs["Emission Color"]); b.inputs["Emission Strength"].default_value=.32; b.inputs["Roughness"].default_value=1; o.data.materials.append(m)
    mark("ground")
    # 光、鏡頭
    w=bpy.data.worlds.new("w"); S.world=w; w.use_nodes=True; w.node_tree.nodes["Background"].inputs[0].default_value=lin(T["world"][0]); w.node_tree.nodes["Background"].inputs[1].default_value=T["world"][1]
    light("SUN",(0,0,9),T["key"][1],T["key"][0],.1,(math.radians(-52),0,math.radians(28))); light("AREA",(-6,-5,4.5),90*T["fill"][0],"#c0a8ff",3,(math.radians(52),0,math.radians(-8))); light("AREA",(4.2,-5,4.5),130*T["fill"][1],"#ffb27a",3,(math.radians(52),0,math.radians(8))); light("SUN",(0,0,9),.75*T["back"],T.get("front","#c79ad0"),.4,(math.radians(58),0,math.radians(-20)))

if PART=="bg":
    info={"size":[PW,PH],"cameras":{}}
    for c in CAMS:
        aim(c,4); S.eevee.taa_render_samples=48; cd.dof.use_dof=True; cd.dof.focus_distance=CAMS[c][0]; cd.dof.aperture_fstop=.9
        R.film_transparent=False; show("sky"); shot(f"sky-{c}")
        R.film_transparent=True; show("ground","pit"); shot(f"land-{c}")
        slots=[v for p in zip(LEFT,RIGHT) for v in p]
        x0,_,u=to_screen((0,82,0)); moon=[]
        for i in range(21):
            e=i/20; a,b,u=to_screen(((e-.5)*30,82,8.2+5.2*math.sin(e*math.pi))); moon.append([round(a,2),round(b,2)])
        info["cameras"][c]={"fire":boxat(fx,fy,*FIRE),"moon":{"size":round(3.8*u,2),"path":moon},
            "slots":[{"side":"l" if x<0 else "r","box":boxat(x,depth(x),*PERSON)} for x in slots][:{"near":3,"mid":5,"far":8}[c]]}
    json.dump(info,open(f"{OUT}/camp.json","w"))
if PART=="fire":
    aim("near",4); S.eevee.taa_render_samples=24; R.film_transparent=True; show("pit")
    for o in LAYER["pit"]: o.is_holdout=True
    for lv,left in enumerate((.1,.3,.5,.7,1),1):
        for f in range(4):
            fire(left,f); mark("flame"); shot(f"fire-{lv}-{f}")
            for o in LAYER.pop("flame"): bpy.data.objects.remove(o)
    json.dump(boxat(fx,fy,*FIRE),open(f"{OUT}/fire-crop.json","w"))
if PART=="people":
    aim("near",4); S.eevee.taa_render_samples=32; R.film_transparent=True; crops={}
    for j in JOBS:
        for side,x in (("l",LEFT[0]),("r",RIGHT[0])):
            before=set(bpy.data.objects); person(j,x,depth(x),.36 if x<0 else -.32); mark("who"); show("who"); shot(f"{j}-{side}")
            crops[side]=boxat(x,depth(x),*PERSON); crops["head"]=boxat(x,depth(x),.72,1.28,2.72)
            LAYER.pop("who"); [bpy.data.objects.remove(o) for o in set(bpy.data.objects)-before]
    json.dump(crops,open(f"{OUT}/people-crop.json","w"))
if PART=="town":
    random.seed(3)
    box((40,14,1.2),(0,4,-.6),"#3a3550",bevel=0); box((40,3,.12),(0,-3.6,.02),"#57506e",bevel=.02)
    WALL=["#8d7a80","#a08a7c","#7c7390","#94807a","#6f7391"]; ROOF=["#6b3547","#3f4a7c","#59405f","#7a4a3c"]
    OFF=[0,.45,.2,.7,.1,.5,.3,.8,.15,.55,0,.4,.25]
    for i,o in enumerate(OFF):
        x=-12+2*i; h=7.75+o; w=1.78; y=.25*(i%3)
        box((w,1.8,h),(x,y+.9,h/2),WALL[i*3%5],bevel=.03); box((w+.14,1.9,.35+o),(x,y+.88,(.35+o)/2),"#5d5768",bevel=.03)
        rf=ROOF[i*5%4]; a=w*.60
        if i%4==1: cone(a*1.3,0,2.2,(x,y+.9,h+1.1),rf,(0,0,math.pi/4),4,smooth=False)
        else:
            z=1.1+.25*(i%3); mesh([(-a,-a,0),(a,-a,0),(a,a,0),(-a,a,0),(0,-a,z),(0,a,z)],[(0,1,4),(1,2,5,4),(2,3,5),(3,0,4,5)],rf,(x,y+.9,h)); box((.28,.28,.9),(x+.45,y+1.2,h+.7),"#5d4a55",bevel=.02)
        for f in range(7):
            z=.95+o+.98*f; box((.92,.08,.72),(x,y-.02,z),"#4a3440",bevel=.02); box((.76,.06,.56),(x,y-.06,z),mat("#1c1a33",.35),bevel=0); box((1.02,.16,.07),(x,y-.09,z-.39),"#6b5560",bevel=.01)
    for x in(-13.1,-5,3,11,13.2):
        limb((x,-3,0),(x,-3,1.5),.05,.035,"#2a2540"); ball(.15,(x,-3,1.6),mat("#ffc061",1,4)); light("POINT",(x,-3.3,1.6),45,"#ffb060",.2)
    w=bpy.data.worlds.new("w"); S.world=w; w.use_nodes=True; w.node_tree.nodes["Background"].inputs[0].default_value=lin("#59609c"); w.node_tree.nodes["Background"].inputs[1].default_value=.5
    light("SUN",(0,0,9),1.6,"#9fb0ff",.1,(math.radians(50),0,math.radians(28))); light("SUN",(0,0,9),.8,"#e0a0b0",.4,(math.radians(62),0,math.radians(-30)))
    S.eevee.taa_render_samples=48; cd.type="ORTHO"; cd.ortho_scale=28; cam.location=(0,-20,5.6); cam.rotation_euler=(math.pi/2,0,0)
    ball(.62,(-11.4,82,10.6),mat("#fff0cf",1,1.6))
    R.resolution_x,R.resolution_y=2000,840; shot("town"); k=1000/28
    json.dump({"size":[1000,420],"window":[27,20],"weeks":[[[round(500+(-12+2*i)*k,1),round(210-(.95+o+.98*(6-d)-5.6)*k,1)] for d in range(7)] for i,o in enumerate(OFF)]},open(f"{OUT}/town.json","w"))
