"""Public Delta API client only; deliberately no private/order endpoints."""
import requests

class DeltaPublicClient:
    def __init__(self, base_url, timeout=15):
        self.base_url=base_url.rstrip("/")
        self.session=requests.Session()
        self.timeout=timeout

    def _get(self,path,params=None):
        r=self.session.get(self.base_url+path,params=params,timeout=self.timeout)
        r.raise_for_status()
        payload=r.json()
        if payload.get("success") is False:
            raise RuntimeError(f"Delta API error: {payload}")
        return payload.get("result",payload)

    def products(self):
        return self._get("/v2/products")

    def candles(self,symbol,resolution,start,end):
        return self._get("/v2/history/candles",{"symbol":symbol,"resolution":resolution,"start":int(start),"end":int(end)})
