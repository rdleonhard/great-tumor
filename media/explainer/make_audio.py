import subprocess, wave, json, os, numpy as np
from script import SCENES
SR=44100; VOICE='Daniel'; RATE='168'
LEAD=1.2; GAP=0.38; SCENE_GAP=1.0; TAIL=3.5
os.makedirs('wav',exist_ok=True)
t=LEAD; chunks=[np.zeros(int(LEAD*SR),dtype=np.int16)]; timeline=[]
for si,(name,sents) in enumerate(SCENES):
    s0=t-(SCENE_GAP/2 if si else LEAD); items=[]
    for i,(cap,spoken) in enumerate(sents):
        fn=f'wav/{si}_{i}.wav'
        subprocess.run(['say','-v',VOICE,'-r',RATE,'-o',fn,'--data-format=LEI16@44100',cap],check=True)
        w=wave.open(fn); a=np.frombuffer(w.readframes(w.getnframes()),dtype=np.int16); w.close()
        d=len(a)/SR; items.append({'cap':cap,'t0':round(t,3),'t1':round(t+d,3)})
        chunks.append(a); t+=d
        g=GAP if i<len(sents)-1 else (SCENE_GAP if si<len(SCENES)-1 else TAIL)
        chunks.append(np.zeros(int(g*SR),dtype=np.int16)); t+=g
    s1=t-(SCENE_GAP/2 if si<len(SCENES)-1 else 0)
    timeline.append({'name':name,'t0':round(s0,3),'t1':round(s1,3),'sents':items})
audio=np.concatenate(chunks)
w=wave.open('narration.wav','w'); w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR); w.writeframes(audio.tobytes()); w.close()
json.dump({'duration':round(len(audio)/SR,3),'scenes':timeline},open('timeline.json','w'),indent=1)
print('total',round(len(audio)/SR,1))
for s in timeline: print(s['name'],s['t0'],s['t1'],[round(x['t1']-x['t0'],1) for x in s['sents']])
