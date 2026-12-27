"""Real MCP client integration check against a separate local evaluation account."""
import asyncio
import json
import urllib.request
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

API="http://127.0.0.1:8003"
MCP="http://127.0.0.1:8001/mcp"

def data(result):
    if result.isError: raise RuntimeError("MCP returned an error")
    if result.structuredContent is not None: return result.structuredContent
    for item in result.content:
        if getattr(item,"type",None)=="text": return json.loads(item.text)
    raise RuntimeError("No tool data")

async def main():
    payload={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}
    req=urllib.request.Request(API+"/api/eval/token",data=json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=15) as response: token=json.load(response)["token"]
    async with streamablehttp_client(MCP,headers={"Authorization":"Bearer "+token}) as (read,write,_):
        async with ClientSession(read,write) as client:
            await client.initialize()
            listed=(await client.list_tools()).tools
            names={t.name for t in listed}
            required={"search_restaurants","get_menu","add_to_cart","view_cart","preview_order","place_order","track_order","cancel_order"}
            assert required<=names,required-names
            async def call(name,arguments):
                result=data(await client.call_tool(name,arguments=arguments))
                assert not result.get("error"),result
                print("PASS",name,flush=True)
                return result
            await call("search_restaurants",{"city":"Bengaluru","min_rating":4.5})
            await call("get_menu",{"restaurant_id":"R001","diet":"veg"})
            await call("add_to_cart",{"dish_id":"D0007","quantity":1})
            cart=await call("view_cart",{})
            assert cart["total"]==286
            preview=await call("preview_order",{})
            assert preview["confirmation_id"] and preview["total"]==316
            placed=await call("place_order",{"confirmation_id":preview["confirmation_id"]})
            assert placed["status"]=="PLACED"
            tracked=await call("track_order",{"order_id":placed["order_id"]})
            assert tracked["order_id"]==placed["order_id"]
            cancelled=await call("cancel_order",{"order_id":placed["order_id"]})
            assert cancelled["status"]=="CANCELLED"
            print("MCP direct client flow verified on a temporary user.")

if __name__=="__main__":asyncio.run(main())
