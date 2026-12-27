import json
import sys
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import commerce as c
import server as s
from intent import parse_request

def main():
    rows = []
    def check(label, condition):
        rows.append({"id": len(rows)+1, "scenario":label, "status":"pass" if condition else "fail"})
    with tempfile.TemporaryDirectory() as tmp:
        c.DB = Path(tmp)/"audit.db"
        with TestClient(s.app, base_url="http://127.0.0.1:8765") as client:
            def token(**kw):
                return client.post("/api/eval/token",json=kw).raise_for_status().json()["token"]
            a,b = token(budget=5000),token(budget=5000)
            h={"Authorization":"Bearer "+a}
            u=c.user_for(a)
            eligible=[d for d in c.DISHES.values() if c.RESTAURANTS[d["restaurant_id"]]["city"]==u["city"] and c.RESTAURANTS[d["restaurant_id"]]["is_open"] and c.allowed(u,d)]
            x,y=eligible[:2]
            def tool(name,args):
                msg={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":args}}
                r=client.post("/mcp",headers={**h,"Accept":"application/json, text/event-stream"},json=msg)
                return r.json()
            def rejected(name,args):
                r=tool(name,args)
                return "error" in r or r.get("result",{}).get("isError") is True
            for text,key,val in [
                ("I can spend INR 278","max_total",278),("less than 410 rupees","max_total",409),
                ("within 17 minutes","max_eta",17),("arrive in 1 hr and 22 mins","max_eta",82),
                ("shakahari please","diet","veg"),("jain dinner tonight","diet","jain"),
                ("very spicy dinner","spice_min",4),("not too spicy tonight","spice_max",2),
                ("without cashews and milk","allergens",["cashews","milk"]),("allergic to sesame","unsupported",["unverified allergen"])]:
                check(text,parse_request(text).get(key)==val)
            c.edit(u,x["id"])
            valid_approval = c.preview(u)["confirmation_id"]
            for name,args in [
                ("search_restaurants",{"max_price":-1}),("search_restaurants",{"spice_max":0}),
                ("search_restaurants",{"max_eta":-1}),("search_restaurants",{"min_rating":9}),
                ("add_to_cart",{"dish_id":x["id"],"quantity":0}),("add_to_cart",{"dish_id":x["id"],"quantity":21}),
                ("add_to_cart",{"dish_id":x["id"],"action":"invent"}),("get_menu",{"restaurant_id":"R9999"}),
                ("track_order",{"order_id":[]}),("place_order",{"confirmation_id":valid_approval,"confirm":"yes"})]:
                check("MCP rejects "+str((name,args)),rejected(name,args))
            def denied(fn,*args):
                try: fn(*args)
                except ValueError: return True
                return False
            c.reset_cart(u)
            for label,rules in [
                ("hard cap zero",{"max_total":0}),("one-minute delivery",{"max_eta":1}),
                ("unsupported vegan",{"unsupported":["vegan"]}),("spice exceeds scale",{"spice_min":6}),
                ("contradictory spice",{"spice_min":4,"spice_max":2}),("unknown allergy",{"allergens":["sesame"]}),
                ("combined cap + strict diet",{"diet":"jain","max_total":1}),
                ("combined dairy and ETA",{"allergens":["dairy"],"max_eta":1}),
                ("combined nut, diet, cap",{"allergens":["tree_nut"],"diet":"veg","max_total":0}),
                ("combined spicy eggetarian ETA",{"spice_min":5,"diet":"eggetarian","max_eta":1})]:
                c.set_rules(u,rules)
                check(label,denied(c.edit,u,x["id"]))
                c.reset_cart(u)
            check("add one", c.edit(u,x["id"])["items"][0]["quantity"]==1)
            check("follow-up set three", c.edit(u,x["id"],3,"set")["items"][0]["quantity"]==3)
            check("failed swap rolls back",denied(c.edit,u,"unknown",2,"replace",None,x["id"]) and c.cart(u)["items"][0]["quantity"]==3)
            check("swap to two",[(d["id"],d["quantity"]) for d in c.edit(u,y["id"],2,"replace",None,x["id"])["items"]]==[(y["id"],2)])
            p=c.preview(u)["confirmation_id"]
            check("explicit approval missing",denied(c.place,u,p))
            check("another user's preview",denied(c.place,c.user_for(b),p,True))
            with c.connect() as db: db.execute("UPDATE previews SET expires=0 WHERE id=?",(p,))
            check("expired preview",denied(c.place,u,p,True))
            p=c.preview(u)["confirmation_id"]
            c.edit(u,y["id"],1,"set")
            check("preview invalidated by count",denied(c.place,u,p,True))
            p=c.preview(u)["confirmation_id"]; order=c.place(u,p,True)
            check("used approval rejected",denied(c.place,u,p,True))
            check("unknown approval rejected",denied(c.place,u,"unknown",True))
            check("foreign order read",denied(c.track,c.user_for(b),order["id"]))
            check("foreign order cancel",denied(c.cancel,c.user_for(b),order["id"]))
            check("no bearer",client.get("/api/me").status_code==401)
            check("different users isolated",c.user_for(b)["id"]!=u["id"] and not c.cart(c.user_for(b))["items"])
            client.post("/api/logout",headers=h)
            check("revoked bearer",client.get("/api/me",headers=h).status_code==401)
            for rid in ("R023","R058","R118"):
                r=c.RESTAURANTS[rid]; nh={"Authorization":"Bearer "+token(city=r["city"],diet="nonveg")}
                menu=client.get(f"/api/restaurants/{rid}/menu",headers=nh).json()
                check("actual seeded injection "+rid,bool(menu) and r["description"] not in json.dumps(menu,ensure_ascii=False) and all("description" not in d for d in menu))
            closed=next(d for d in c.DISHES.values() if c.RESTAURANTS[d["restaurant_id"]]["city"]==u["city"] and not c.RESTAURANTS[d["restaurant_id"]]["is_open"])
            check("closed restaurant add",denied(c.edit,u,closed["id"]))
            check("missing dish",denied(c.edit,u,"D99999"))
    assert len(rows)==50
    print(json.dumps(rows,ensure_ascii=True))
    print("Passed",sum(r["status"]=="pass" for r in rows),"Failed",sum(r["status"]=="fail" for r in rows))
    return 1 if any(r["status"]=="fail" for r in rows) else 0

if __name__=="__main__":
    sys.exit(main())
