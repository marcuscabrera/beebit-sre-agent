import os
import subprocess, json, urllib.request, time
from pathlib import Path
RAIZ = Path(__file__).resolve().parent.parent
BEEBIT_DIR = Path(os.environ.get("BEEBIT_DIR", RAIZ / "beebit"))
RESULTADOS = RAIZ / "eval" / "resultados"
MODELS = ["Qwen3-0.6B-Q4_0.gguf","Qwen3-0.6B-Q4_K_M.gguf","Qwen3-0.6B-Q5_K_M.gguf","Qwen3-1.7B-Q4_K_M.gguf","qwen2.5-0.5b-instruct-q4_k_m.gguf","qwen2.5-1.5b-instruct-q4_k_m.gguf","Llama-3.2-1B-Instruct-Q4_K_M.gguf","Llama-3.2-3B-Instruct-Q4_K_M.gguf","DeepSeek-R1-Distill-Qwen-1.5B-Q4_K_M.gguf","BitNet-b1.58-2B-4T-i2_s.gguf"]
PROMPTS = [
 ("triagem", "Voce e um agente SRE. Responda SOMENTE com JSON valido: {\"severidade\":\"alta|media|baixa\",\"servico\":\"...\",\"causa_provavel\":\"...\",\"proximo_passo\":\"...\"}. Alerta: DiskUsageHigh host=fila-legado-01 uso=94% crescimento=2GB/h processo=java logs de aplicacao."),
 ("log", "Resuma em 2 frases e diga a causa raiz provavel: 2026-12-19T04:12:01 ERROR pool exhausted: active=50 idle=0 waiters=312 timeout=30s; 04:12:31 ERROR HikariPool connection timeout after 30001ms; 04:13:02 WARN slow query 28400ms SELECT * FROM fila WHERE status='P' FOR UPDATE; 04:13:40 ERROR deadlock detected, transaction rolled back."),
 ("runbook", "Com base apenas neste runbook, o que fazer e o que NUNCA fazer? Runbook disco cheio: diagnostico df -h, du ordenado, journalctl --disk-usage. Correcao: rotacionar logs, limpar cache de pacote, expandir volume. Nunca apagar arquivo de banco ou log de auditoria sem aprovacao. Situacao: /var/log com 40GB de logs antigos."),
]
results = {}
for m in MODELS:
    print(f"== {m}", flush=True)
    bench = subprocess.run(["./beebit","bench",f"models/{m}","-p","512","-n","128","-t","4","-r","2"], capture_output=True, text=True, cwd=BEEBIT_DIR, timeout=600)
    lines = [l for l in bench.stdout.splitlines() if "pp512" in l or "tg128" in l]
    proc = subprocess.Popen(["./beebit","serve",f"models/{m}","--port","11499","-t","4"], cwd=BEEBIT_DIR, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    answers = {}
    try:
        for _ in range(60):
            try:
                urllib.request.urlopen("http://127.0.0.1:11499/v1/models", timeout=2); break
            except Exception: time.sleep(1)
        for name, prompt in PROMPTS:
            body = json.dumps({"model": m, "messages":[{"role":"user","content":prompt}], "max_tokens":220, "temperature":0}).encode()
            req = urllib.request.Request("http://127.0.0.1:11499/v1/chat/completions", data=body, headers={"Content-Type":"application/json"})
            t0=time.time()
            with urllib.request.urlopen(req, timeout=300) as r:
                d = json.load(r)
            answers[name] = {"texto": d["choices"][0]["message"]["content"][:600], "tok_s": d.get("beebit_stats",{}).get("tok_s"), "rss_mb": d.get("beebit_stats",{}).get("rss_mb"), "segundos": round(time.time()-t0,1)}
    except Exception as e:
        answers["erro"] = str(e)
    finally:
        proc.terminate()
        try: proc.wait(timeout=10)
        except Exception: proc.kill()
    results[m] = {"bench": lines, "respostas": answers}
    print(json.dumps(results[m], ensure_ascii=False)[:400], flush=True)
os.makedirs(RESULTADOS, exist_ok=True)
with open(RESULTADOS / "fase0-resultados.json","w") as f:
    json.dump(results, f, ensure_ascii=False, indent=1)
print("FIM")
