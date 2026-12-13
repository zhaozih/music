import subprocess,sys,json,pathlib,tempfile
p=pathlib.Path("film-research-synthetic.mp4")
try:
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i","color=red:s=320x180:r=24:d=2","-f","lavfi","-i","color=blue:s=320x180:r=24:d=2","-f","lavfi","-i","sine=frequency=440:duration=4","-filter_complex","[0:v][1:v]concat=n=2:v=1:a=0[v]","-map","[v]","-map","2:a","-c:v","libx264","-c:a","aac",str(p)],check=True)
    with tempfile.TemporaryDirectory() as d:
        for mode,extra in [("full",["--fps","1"]),("deep",["--start","1","--end","3","--fps","0","--width","0","--image-format","png"])]:
            out=pathlib.Path(d)/mode
            subprocess.run([sys.executable,"tools/film-research/pipeline.py","--mode",mode,"--paths",str(p),"--out",str(out),"--asr","none",*extra],check=True)
            root=out/"film_01"
            m=json.loads((root/"manifest.json").read_text())
            f=json.loads((root/"frame_index.json").read_text())
            s=json.loads((root/"shot_index.json").read_text())
            assert not m["errors"] and len(s)==2, (m,s)
            assert all((root/x["file"]).is_file() for x in f)
            assert (root/"mixed.flac").stat().st_size>0 and (root/"viewing_copy.mp4").stat().st_size>0
            assert all(x["time"]>=m["range"][0] and x["time"]<m["range"][1] for x in f)
            if mode=="deep":assert len(f)==48 and f[0]["width"]==320, len(f)
    print("PASS: synthetic full/deep visual coverage, hard cut candidate, original frame timestamps, audio and preview. No ASR/AI separation accuracy asserted.")
finally:p.unlink(missing_ok=True)
