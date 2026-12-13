"""Integration tests on an existing authorized repository sample, not a film-quality benchmark."""
import json, pathlib, subprocess, sys
import soundfile as sf
import numpy as np
SRC = "dy/reference/小说怎么写.mp4"
BASE = pathlib.Path("film-test-results")
def execute(mode, extra, label):
    out = BASE / label
    subprocess.run([sys.executable,"tools/film-research/pipeline.py","--mode",mode,"--paths",SRC,"--out",str(out),"--asr","small","--features",*extra],check=True)
    root=out/"film_01"
    read=lambda n:json.loads((root/n).read_text(encoding="utf-8"))
    m=read("manifest.json")
    f=read("frame_index.json")
    s=read("shot_index.json")
    assert not m["errors"],m
    assert f and s and all((root/r["file"]).is_file() for r in f)
    assert all(m["range"][0]-1e-6<=r["time"]<m["range"][1] for r in f)
    assert all(f[i]["time"]<=f[i+1]["time"] for i in range(len(f)-1))
    assert m["modules"]["asr"]["status"]=="completed"
    assert m["modules"]["mixed_features"]["status"]=="completed"
    assert (root/"viewing_copy.mp4").stat().st_size>0
    assert (root/"mixed.flac").stat().st_size>0
    assert read("mixed_transcript.json")["machine_estimate"]
    assert read("master_timeline.json")
    return root,m,f,read
if "--separator" in sys.argv:
    root,m,f,read=execute("deep",["--start","2","--end","8","--fps","2","--separation"],"separator")
    mix,sr=sf.read(root/"mixed.flac",always_2d=True)
    for n in ("speech","music","effects"):
        y,r=sf.read(root/(n+".wav"),always_2d=True)
        assert r==48000 and y.shape[1]==2 and np.isfinite(y).all()
        assert abs(len(y)/r-len(mix)/sr)<.03
    assert m["modules"]["separation"]["status"]=="completed"
    assert read("speech_transcript.json")["machine_estimate"]
    assert isinstance(read("transcript_differences.json"),list)
    assert m["modules"]["music_features"]["status"]=="completed"
else:
    root,m,f,read=execute("full",["--fps","1"],"real-full")
    assert m["range"][0]==0 and m["range"][1]==m["duration"]
    assert f[-1]["time"]>m["duration"]-.5
    root2,m2,f2,read2=execute("deep",["--start","2","--end","4","--fps","0","--width","0","--image-format","png"],"real-deep")
    assert len(f2)==m2["modules"]["visual"]["details"]["decoded_frames"]
    assert m2["source_sha256"]==m["source_sha256"]
    assert all(r["file"].endswith(".png") for r in f2)
print("PASS: real source execution and evidence consistency. No human-rated separation, transcript, or film research quality asserted.")
