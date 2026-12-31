"""MongoDB state and trade journal with unique idempotency indexes."""
from pymongo import MongoClient,ASCENDING

class Store:
    def __init__(self,uri,database):
        if not uri: raise ValueError("MONGODB_URI is required for persistent bot operation")
        self.client=MongoClient(uri,serverSelectionTimeoutMS=8000)
        self.db=self.client[database]
        self.db.setups.create_index([("setup_id",ASCENDING)],unique=True)
        self.db.trades.create_index([("trade_id",ASCENDING)],unique=True)
    def ping(self):
        self.client.admin.command("ping")
        return True
    def save_setup_once(self,setup_id,document):
        return self.db.setups.update_one({"setup_id":setup_id},{"$setOnInsert":{"setup_id":setup_id,**document}},upsert=True)
    def setup_exists(self,setup_id):
        return self.db.setups.find_one({"setup_id":setup_id},{"_id":1}) is not None
    def save_trade_once(self,trade_id,document):
        return self.db.trades.update_one({"trade_id":trade_id},{"$setOnInsert":{"trade_id":trade_id,**document}},upsert=True)
    def recent_trades(self,limit=100):
        return list(self.db.trades.find({},{"_id":0}).sort("created_at",-1).limit(limit))
