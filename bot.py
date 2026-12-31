"""Scheduled Delta public-market-data scanner. No authenticated order code."""
import logging
from dotenv import load_dotenv
from config import settings
from market_data.delta_client import DeltaPublicClient

logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
log=logging.getLogger("crt-tbs-paper")

def main():
    load_dotenv()
    settings.validate()
    client=DeltaPublicClient(settings.base_url)
    payload=client.products()
    products=payload if isinstance(payload,list) else payload.get("result",[])
    by_symbol={p.get("symbol"):p for p in products if isinstance(p,dict)}
    for symbol in settings.markets:
        p=by_symbol.get(symbol)
        if not p:
            log.warning("%s: product metadata missing from Delta response",symbol)
            continue
        log.info("%s product_id=%s tick_size=%s contract_value=%s",symbol,p.get("id"),p.get("tick_size"),p.get("contract_value"))
    log.info("Paper scan foundation complete. No positions or orders were submitted.")
    log.info("Configured mode=%s. Live order placement is not implemented.",settings.mode)

if __name__=="__main__":
    main()
