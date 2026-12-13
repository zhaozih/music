#!/usr/bin/env python3
"""Film Research Toolkit v1.0: factual evidence, not artistic judgments."""
import argparse, csv, hashlib, importlib.metadata, json, math, os, pathlib, subprocess, sys, difflib
from fractions import Fraction
import av
import numpy as np
from PIL import Image, ImageDraw

ROOT=pathlib.Path.cwd().resolve()
def run(*args):
    return subprocess.run([str(a) for a in args], check=True)
def ff(*args):
    run("ffmpeg","-nostdin","-hide_banner","-loglevel","error","-y",*args)
def dump(p,x):
    p.write_text(json.dumps(x,ensure_ascii=False,indent=2,allow_nan=False),encoding="utf-8")
def rows(p,fields,data):
    with p.open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=fields,extrasaction="ignore"); w.writeheader(); w.writerows(data)
def probe(p):
    return json.loads(subprocess.check_output(["ffprobe","-v","error","-show_format","-show_streams","-of","json",str(p)]))
def digest(p):
    h=hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda:f.read(1024*1024),b""): h.update(b)
    return h.hexdigest()
def ts(x):
    parts=x.split(":"); v=0.
    if len(parts)>3: raise ValueError("Invalid time")
    for s in parts: v=v*60+float(s)
    if not math.isfinite(v) or v<0: raise ValueError("Invalid time")
    return v
def source(path):
    p=pathlib.Path(path)
    if p.is_absolute() or ".." in p.parts or p.suffix.lower() not in {".mp4",".mov",".mkv",".webm"} or any(c in path for c in ",\n\r*?[]"):
        raise ValueError("Unsafe/unsupported video path")
    q=(ROOT/p).resolve()
    if not q.is_relative_to(ROOT) or not q.is_file(): raise ValueError("Source missing: "+path)
    with q.open("rb") as f: pointer=f.read(80).startswith(b"version https://git-lfs.github.com/spec/v1")
    if pointer:
        run("git","lfs","pull","--include="+p.as_posix(),"--exclude=")
        with q.open("rb") as f:
            if f.read(80).startswith(b"version https://git-lfs.github.com/spec/v1"): raise ValueError("LFS object unavailable")
    return q
def frames(p,origin):
    with av.open(str(p)) as c:
        s=c.streams.video[0]
        for i,f in enumerate(c.decode(s)):
            if f.pts is None: raise ValueError("Video frame lacks PTS")
            yield i,float(f.pts*f.time_base)-origin,f
def sheet(out,items):
    if not items:return
    d=out/"contact_sheets";d.mkdir(exist_ok=True)
    for n in range(0,len(items),12):
        batch=items[n:n+12]; im=Image.new("RGB",(4*320,3*215),"#171717");draw=ImageDraw.Draw(im)
        for k,r in enumerate(batch):
            x=k%4*320;y=k//4*215
            with Image.open(out/r["file"]) as f:
                f.thumbnail((310,183));im.paste(f,(x+(320-f.width)//2,y+3))
            draw.text((x+8,y+188),f'{r["time"]:.3f}s frame {r["frame"]}',fill="white")
        im.save(d/f"sheet_{n//12+1:04d}.jpg",quality=88)
def visual(p,out,origin,start,end,a,events):
    scan=[]; prev=None; previous_t=-math.inf
    for i,t,f in frames(p,origin):
        if t<previous_t-1e-6: raise ValueError("Non-monotonic decoded video PTS")
        previous_t=t
        if t<start-1e-7:continue
        if t>=end-1e-7:break
        rgb=f.reformat(width=160,height=90,format="rgb24").to_ndarray().astype(np.float32)/255
        delta=0. if prev is None else float(np.mean(np.abs(rgb-prev)))
        gray=rgb@np.array([.2126,.7152,.0722])
        scan.append({"frame":i,"time":t,"difference":delta,"luma":float(gray.mean()),"contrast":float(gray.std()),"rgb_mean":[float(v) for v in rgb.mean(axis=(0,1))]})
        prev=rgb
    if not scan:raise ValueError("No decoded frames in requested interval")
    # Candidate hard cuts based on adjacent-frame appearance change, not ground truth.
    # All frame scores retained so quiet cuts and transitions can be reconsidered.
    cuts=[0]+[i for i in range(1,len(scan)) if scan[i]["difference"]>=a.cut_threshold]
    bounds=cuts+[len(scan)]; shots=[]; selections={}
    def select(index,role):
        selections.setdefault(index,set()).add(role)
    for n,(l,r) in enumerate(zip(bounds,bounds[1:]),1):
        shot={"shot":f"S{n:04d}","start":scan[l]["time"],"end":scan[r]["time"] if r<len(scan) else end,"first_frame":scan[l]["frame"],"last_frame":scan[r-1]["frame"],"boundary_score":scan[l]["difference"],"boundary_type":"interval_start" if l==0 else "candidate_cut"}
        shots.append(shot);events.append({"type":"shot_candidate","start":shot["start"],"end":shot["end"],"ref":shot["shot"]})
        for q in (0,.25,.5,.75,1):select(l+round((r-l-1)*q),shot["shot"]+f"_{int(q*100)}")
    step=1./a.fps if a.fps else None
    target=start
    for j,r in enumerate(scan):
        if a.fps==0 or (step and r["time"]>=target-1e-7):
            select(j,"native" if a.fps==0 else "sample")
            if step:
                target=start+(math.floor((r["time"]-start+1e-7)/step)+1)*step
    select(0,"coverage_first");select(len(scan)-1,"coverage_last")
    if len(selections)>a.max_frames:raise ValueError(f"{len(selections)} images exceeds explicit limit {a.max_frames}; reduce fps or split interval")
    chosen={scan[j]["frame"]:(scan[j],sorted(roles)) for j,roles in selections.items()}
    d=out/"frames";d.mkdir(); index=[]
    for i,t,f in frames(p,origin):
        if i not in chosen:
            if i>scan[-1]["frame"]:break
            continue
        rec,roles=chosen[i]; im=f.to_image()
        if a.width:im.thumbnail((a.width,a.width))
        file=f"frames/F{i:08d}.{a.image_format}"
        if a.image_format=="png":im.save(out/file)
        else:im.save(out/file,quality=94,subsampling=0)
        index.append({"frame":i,"time":t,"file":file,"roles":";".join(roles),"width":im.width,"height":im.height})
    if len(index)!=len(chosen):raise RuntimeError("Frame extraction count mismatch")
    dump(out/"frame_index.json",index);rows(out/"frame_index.csv",list(index[0]),index)
    dump(out/"shot_index.json",shots);rows(out/"shot_index.csv",list(shots[0]),shots)
    dump(out/"visual_features.json",scan)
    # Sheets cover the entire requested interval; original-sized stills are separate.
    sheet(out,index)
    return {"decoded_frames":len(scan),"selected_frames":len(index),"first_pts_seconds":scan[0]["time"],"last_pts_seconds":scan[-1]["time"],"candidate_shots":len(shots),"image_format":a.image_format,"width_limit":a.width,"rotation_note":"raw decoded pixel orientation; check source rotation/SAR/HDR metadata"}
def asr(p,out,name,offset,model,events):
    from faster_whisper import WhisperModel
    segments,info=model.transcribe(str(p),language="zh",beam_size=5,vad_filter=True,word_timestamps=True,condition_on_previous_text=False)
    data=[]
    for s in segments:
        item={"start":offset+s.start,"end":offset+s.end,"text":s.text.strip(),"avg_logprob":s.avg_logprob,"no_speech_prob":s.no_speech_prob,"words":[{"start":offset+w.start,"end":offset+w.end,"word":w.word,"probability":w.probability} for w in (s.words or []) if w.start is not None and w.end is not None]}
        data.append(item);events.append({"type":"asr_"+name,"start":item["start"],"end":item["end"],"ref":name,"text":item["text"]})
    dump(out/(name+".json"),{"machine_estimate":True,"language":"zh","segments":data})
    (out/(name+".txt")).write_text("机器转写；可能混入歌词或漏字，需核对原音轨。\n"+"\n".join(f'[{s["start"]:.3f}–{s["end"]:.3f}] {s["text"]}' for s in data),encoding="utf-8")
    return data
def features(p,out,name,offset,events):
    import librosa
    y,sr=librosa.load(str(p),sr=22050,mono=True)
    if not len(y):raise ValueError("Empty sound")
    hop=512; rms=librosa.feature.rms(y=y,hop_length=hop)[0]; chroma=librosa.feature.chroma_stft(y=y,sr=sr,hop_length=hop)
    tempo,beats=librosa.beat.beat_track(y=y,sr=sr,hop_length=hop)
    beat=librosa.frames_to_time(beats,sr=sr,hop_length=hop)+offset
    # Beat and chroma on mixed audio are not music-only evidence.
    times=librosa.frames_to_time(np.arange(len(rms)),sr=sr,hop_length=hop)+offset
    data={"source":name,"estimated_bpm":float(np.asarray(tempo).reshape(-1)[0]),"beat_seconds":beat.tolist(),"rms":[{"time":float(t),"rms":float(v)} for t,v in zip(times,rms)],"chroma_pitch_class_means":chroma.mean(axis=1).tolist(),"pitch_class_order":"C C# D D# E F F# G G# A A# B","note":"features/beat candidates, not verified music events or key"}
    dump(out/(name+"_features.json"),data)
    for t in beat:events.append({"type":"beat_candidate_"+name,"start":float(t),"end":float(t),"ref":name+"_features.json"})
def separate(p,out):
    import soundfile as sf
    import torch
    from bandit_infer import BanditSession
    torch.set_num_threads(min(4,os.cpu_count() or 1))
    temp=out/"bandit_input.wav"
    ff("-i",p,"-ac","2","-ar","48000","-c:a","pcm_f32le",temp)
    y,sr=sf.read(temp,dtype="float32",always_2d=True)
    with BanditSession("v2-multi",device="cpu") as session:
        stems=session.infer(y.T,sample_rate=sr)
    for name in ("speech","music","effects"):
        z=np.asarray(stems[name],dtype=np.float32)
        if z.shape!=y.T.shape or not np.isfinite(z).all():raise ValueError("Invalid separated stem: "+name)
        sf.write(out/(name+".wav"),z.T,sr,subtype="FLOAT")
    temp.unlink()
def process(p,out,a):
    out.mkdir(parents=True);events=[];state={};errors=[]
    meta=probe(p);dump(out/"metadata.json",meta)
    duration=float(meta["format"]["duration"]); origin=float(meta["format"].get("start_time",0))
    if not math.isfinite(duration) or duration<=0:raise ValueError("Invalid duration")
    start=0. if a.mode=="full" else max(0,ts(a.start)-a.context)
    end=duration if a.mode=="full" else min(duration,ts(a.end)+a.context)
    if start>=end or (a.mode=="deep" and ts(a.start)>=ts(a.end)):raise ValueError("Invalid interval")
    manifest={"version":"1.0","source":str(p.relative_to(ROOT)),"source_sha256":digest(p),"source_bytes":p.stat().st_size,"duration":duration,"format_start_time":origin,"range":[start,end],"mode":a.mode,"parameters":vars(a),"time_axis":"seconds relative to container format start; decoded frame PTS minus format start; intervals end-exclusive","source_unchanged":True,"modules":state,"errors":errors,"versions":{}}
    for pkg in ("av","numpy","Pillow","faster-whisper","librosa","soundfile","bandit-infer","torch"):
        try:manifest["versions"][pkg]=importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:pass
    def task(name,fn):
        try:
            result=fn();state[name]={"status":"completed","details":result}
            return result
        except Exception as e:
            state[name]={"status":"failed","error":str(e)};errors.append(name+": "+str(e));return None
    task("visual",lambda:visual(p,out,origin,start,end,a,events))
    # Re-encoded viewing copy. The uploaded source remains authoritative.
    def clip():
        args=["-i",p,"-ss",start,"-t",end-start,"-map","0:v:0","-map","0:a:0?"]
        if a.mode=="full":args+=["-vf","scale=min(1280\\,iw):-2"]
        ff(*args,"-c:v","libx264","-preset","fast","-crf","23" if a.mode=="full" else "17","-pix_fmt","yuv420p","-c:a","aac","-b:a","192k","-movflags","+faststart",out/"viewing_copy.mp4")
        return {"derived":True,"requested_source_range":[start,end],"actual":probe(out/"viewing_copy.mp4")["format"].get("duration"),"warning":"re-encoded viewing copy; no claim of frame-exact audio/video alignment, use original PTS for precise evidence"}
    task("viewing_copy",clip)
    audio_streams=[s for s in meta["streams"] if s["codec_type"]=="audio"]
    if audio_streams:
        def audio():
            aligned=out/"_aligned.flac"
            ff("-copyts","-start_at_zero","-i",p,"-map","0:a:0","-vn","-af","aresample=async=1:first_pts=0","-c:a","flac",aligned)
            ff("-i",aligned,"-ss",start,"-t",end-start,"-c:a","flac",out/"mixed.flac")
            aligned.unlink()
            return {"stream":audio_streams[0]["index"],"other_streams_not_processed":[s["index"] for s in audio_streams[1:]],"decoded_mix":True,"alignment_method":"format-origin alignment using FFmpeg aresample, then crop","source_offset_seconds":start,"duration":probe(out/"mixed.flac")["format"].get("duration")}
        task("mixed_audio",audio)
        mix=out/"mixed.flac"
        if state["mixed_audio"]["status"]=="completed":
            if a.features:task("mixed_features",lambda:features(mix,out,"mixed",start,events))
            else:state["mixed_features"]={"status":"not_requested"}
            if a.separation:task("separation",lambda:separate(mix,out))
            else:state["separation"]={"status":"not_requested"}
            if state["separation"]["status"]=="completed" and a.features:
                task("music_features",lambda:features(out/"music.wav",out,"music",start,events))
                task("effects_features",lambda:features(out/"effects.wav",out,"effects",start,events))
            if a.asr!="none":
                def transcribe():
                    from faster_whisper import WhisperModel
                    model=WhisperModel(a.asr,device="cpu",compute_type="int8",cpu_threads=min(4,os.cpu_count() or 1))
                    m=asr(mix,out,"mixed_transcript",start,model,events)
                    if state["separation"]["status"]=="completed":
                        s=asr(out/"speech.wav",out,"speech_transcript",start,model,events)
                        diff=[]
                        for x in m:
                            match=[y for y in s if y["start"]<x["end"] and y["end"]>x["start"]]
                            other="".join(y["text"] for y in match)
                            score=difflib.SequenceMatcher(None,x["text"],other).ratio()
                            if score<.8:diff.append({"start":x["start"],"end":x["end"],"mixed":x["text"],"speech_candidates":other,"similarity":score,"review_required":True})
                        for y in s:
                            if not any(x["start"]<y["end"] and x["end"]>y["start"] for x in m):diff.append({"start":y["start"],"end":y["end"],"mixed":"","speech_candidates":y["text"],"review_required":True})
                        dump(out/"transcript_differences.json",diff)
                    return {"mixed_segments":len(m),"human_verified":False}
                task("asr",transcribe)
            else:state["asr"]={"status":"not_requested"}
    else:state["mixed_audio"]={"status":"no_audio"}
    events.sort(key=lambda e:(e["start"],e["type"]))
    dump(out/"master_timeline.json",events);rows(out/"master_timeline.csv",["type","start","end","ref","text"],events)
    dump(out/"manifest.json",manifest)
    (out/"QUALITY_REPORT.md").write_text("# 证据处理质量报告\n\n原始视频 SHA256："+manifest["source_sha256"]+"\n\n时间范围："+str([start,end])+"\n\n"+"\n".join("- "+k+": "+v["status"] for k,v in state.items())+"\n\n"+("\n".join("- "+x for x in errors) if errors else "未捕获模块运行错误（不代表艺术内容已核验）。")+"\n\n镜头仅为候选；音源分离、转写、音乐特征均为估计；不具备人工验证。预览视频非原始画质，原始作品优先。未检测不等于不存在。\n",encoding="utf-8")
    return manifest
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--mode",choices=["full","deep"],required=True)
    ap.add_argument("--paths",required=True,help="one path per line, or JSON array")
    ap.add_argument("--start",default="0");ap.add_argument("--end",default="10");ap.add_argument("--context",type=float,default=0)
    ap.add_argument("--fps",type=float,default=1,help="0 = every decoded source frame")
    ap.add_argument("--width",type=int,default=960,help="0 = original decoded pixels; otherwise maximum edge")
    ap.add_argument("--image-format",choices=["jpg","png"],default="jpg")
    ap.add_argument("--asr",choices=["none","small","medium","large-v3"],default="medium")
    ap.add_argument("--separation",action="store_true");ap.add_argument("--features",action="store_true")
    ap.add_argument("--cut-threshold",type=float,default=.22);ap.add_argument("--max-frames",type=int,default=5000)
    ap.add_argument("--out",default="film-evidence")
    a=ap.parse_args()
    if a.fps not in (0,1,2,5,10,15) or a.width<0 or a.max_frames<1 or not 0<a.cut_threshold<=1 or not math.isfinite(a.context) or not 0<=a.context<=60:ap.error("Invalid sampling parameters")
    paths=json.loads(a.paths) if a.paths.strip().startswith("[") else a.paths.splitlines()
    if not isinstance(paths,list) or not all(isinstance(p,str) and p.strip() for p in paths) or not paths or len(paths)>10:ap.error("Provide 1–10 paths")
    if a.mode=="deep" and (len(paths)!=1 or ts(a.end)-ts(a.start)+2*a.context>120):ap.error("Deep: one video, maximum 120 seconds with context")
    output=pathlib.Path(a.out);output.mkdir(parents=True,exist_ok=False)
    index=[];failed=False
    for i,path in enumerate(paths,1):
        name=f"film_{i:02d}"
        try:
            p=source(path.strip());m=process(p,output/name,a);index.append({"directory":name,"source":path,"manifest":name+"/manifest.json","errors":m["errors"]});failed|=bool(m["errors"])
        except Exception as e:
            index.append({"directory":name,"source":path,"errors":[str(e)]});failed=True
    dump(output/"MASTER_INDEX.json",index)
    (output/"README.md").write_text("# 影视研究证据包\n\n先读 MASTER_INDEX.json 与各影片 manifest.json、QUALITY_REPORT.md。原始影片是第一手资料。时间单位为秒，以容器起始时间为零。frame_index 是真实解码帧PTS；shot_index 是镜头候选，非人工定稿；viewing_copy 为连续有声重编码预览。mixed.flac 是解码混音；speech/music/effects 是分离估计。算法数据不能代替视听、艺术鉴赏。失败模块及不确定项务必核查。源影片不打包，不修改。深度提取可指定原始时间范围，保留同一时间轴。",encoding="utf-8")
    print(json.dumps(index,ensure_ascii=False))
    if failed:sys.exit(1)
if __name__=="__main__":main()
