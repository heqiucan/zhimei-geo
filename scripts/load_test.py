"""Read-only load test. Usage: python scripts/load_test.py <users> <seconds>  (demo login admin@demo-clinic.local / 123456 by default; edit the credentials for your own account)."""
import asyncio, httpx, time, sys, statistics, json
BASE="http://127.0.0.1:8020/api/v1"
USERS=int(sys.argv[1]); DUR=float(sys.argv[2])
async def main():
    async with httpx.AsyncClient(timeout=60) as c:
        tok=(await c.post(BASE+"/auth/login",json={"email":"admin@demo-clinic.local","password":"123456"})).json()["access_token"]
        h={"Authorization":"Bearer "+tok}
        pid=[x["id"] for x in (await c.get(BASE+"/geo/projects",headers=h)).json() if "上海" in x["name"]][0]
    P=f"/geo/projects/{pid}"
    paths=[P+"/monitor/overview",P+"/monitor/questions",P+"/monitor/observations/paged?limit=20",f"/kb/projects/{pid}/sources",P+"/workflow/agents",P+"/reports/summary","/geo/projects"]
    lat={p:[] for p in paths}; errs=[0]; codes={}
    stop=time.time()+DUR
    async def user(i):
        async with httpx.AsyncClient(timeout=60,headers=h) as c:
            k=i
            while time.time()<stop:
                p=paths[k%len(paths)]; k+=1
                t=time.time()
                try:
                    r=await c.get(BASE+p); codes[r.status_code]=codes.get(r.status_code,0)+1
                    if r.status_code>=400: errs[0]+=1
                except Exception as e: errs[0]+=1; codes[type(e).__name__]=codes.get(type(e).__name__,0)+1
                lat[p].append(time.time()-t)
                await asyncio.sleep(0.05)
    t0=time.time(); await asyncio.gather(*[user(i) for i in range(USERS)]); el=time.time()-t0
    allv=sorted(x for v in lat.values() for x in v)
    print(f"users={USERS} reqs={len(allv)} rps={len(allv)/el:.0f} errors={errs[0]} codes={codes}")
    print(f"p50={allv[len(allv)//2]*1000:.0f}ms p95={allv[int(len(allv)*.95)]*1000:.0f}ms max={allv[-1]*1000:.0f}ms")
    for p,v in lat.items():
        if v: v=sorted(v); print(f"  {p.split('/')[-1][:28]:28s} n={len(v):4d} p50={v[len(v)//2]*1000:5.0f}ms p95={v[int(len(v)*.95)]*1000:5.0f}ms")
asyncio.run(main())
