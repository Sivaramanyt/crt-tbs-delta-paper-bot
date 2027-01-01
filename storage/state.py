"""MongoDB persistence for idempotent candles, checkpoints, setups and trades."""
from pymongo import ASCENDING, MongoClient, UpdateOne


class Store:
    def __init__(self, uri, database):
        if not uri:
            raise ValueError("MONGODB_URI is required for persistent bot operation")
        self.client = MongoClient(uri, serverSelectionTimeoutMS=8000)
        self.db = self.client[database]
        self.db.setups.create_index([("setup_id", ASCENDING)], unique=True)
        self.db.trades.create_index([("trade_id", ASCENDING)], unique=True)
        self.db.tbs_candidates.create_index([("candidate_id", ASCENDING)], unique=True)
        self.db.signal_candidates.create_index([("signal_candidate_id", ASCENDING)], unique=True)
        # Stage-specific candidates may share a CRT setup; retain identity uniqueness only.
        if "setup_id_1" in self.db.signal_candidates.index_information():
            self.db.signal_candidates.drop_index("setup_id_1")
        self.db.model1_diagnostics.create_index([("setup_id", ASCENDING)], unique=True)
        self.db.entry_states.create_index([("setup_id", ASCENDING)], unique=True)
        self.db.sizing_candidates.create_index([("setup_id", ASCENDING)], unique=True)
        self.db.paper_orders.create_index([("order_id", ASCENDING)], unique=True)
        # One CRT setup may create sequential paper-only attempts across stages.
        if "setup_id_1" in self.db.paper_orders.index_information():
            self.db.paper_orders.drop_index("setup_id_1")
        self.db.candles.create_index(
            [("symbol", ASCENDING), ("timeframe", ASCENDING), ("time", ASCENDING)],
            unique=True,
        )
        self.db.checkpoints.create_index([("checkpoint_id", ASCENDING)], unique=True)

    def ping(self):
        self.client.admin.command("ping")
        return True

    def save_setup_once(self, setup_id, document):
        return self.db.setups.update_one(
            {"setup_id": setup_id},
            {"$setOnInsert": {"setup_id": setup_id, **document}},
            upsert=True,
        )

    def setup_exists(self, setup_id):
        return self.db.setups.find_one({"setup_id": setup_id}, {"_id": 1}) is not None

    def save_tbs_candidate_once(self, candidate):
        return self.db.tbs_candidates.update_one(
            {"candidate_id": candidate["candidate_id"]},
            {"$setOnInsert": candidate},
            upsert=True,
        )

    def save_signal_candidate_once(self, candidate):
        # A deterministic ID makes each stage/candle candidate idempotent.
        return self.db.signal_candidates.update_one(
            {"signal_candidate_id": candidate["signal_candidate_id"]},
            {"$setOnInsert": candidate},
            upsert=True,
        )

    def save_model1_diagnostic(self, document):
        """Upsert the latest read-only Model #1 diagnostic for a CRT setup."""
        return self.db.model1_diagnostics.update_one(
            {"setup_id": document["setup_id"]}, {"$set": document}, upsert=True
        )

    def save_sizing_candidate(self, setup_id, document):
        """Upsert the latest paper sizing preview; never create a trade."""
        self.db.sizing_candidates.update_one(
            {"setup_id": setup_id},
            {"$set": {"setup_id": setup_id, **document}},
            upsert=True,
        )

    def sizing_candidate(self, setup_id):
        return self.db.sizing_candidates.find_one(
            {"setup_id": setup_id}, {"_id": 0}
        )

    def save_pending_order_once(self, order):
        """Create one deterministic stage-specific paper order; never send an exchange order."""
        return self.db.paper_orders.update_one(
            {"order_id": order["order_id"]},
            {"$setOnInsert": order},
            upsert=True,
        )

    def paper_order(self, order_id):
        return self.db.paper_orders.find_one(
            {"order_id": order_id}, {"_id": 0}
        )

    def update_pending_order(self, order_id, expected_last_time, updated_order):
        """Compare-and-set one pending order to keep candle evaluation idempotent."""
        fields = {
            key: value for key, value in updated_order.items()
            if key not in ("_id", "order_id", "setup_id")
        }
        return self.db.paper_orders.update_one(
            {
                "order_id": order_id,
                "status": "pending",
                "last_evaluated_candle_time": int(expected_last_time),
            },
            {"$set": fields},
        )

    def open_paper_positions_for_symbol(self, symbol):
        return list(self.db.paper_orders.find(
            {"symbol": symbol, "status": "open"}, {"_id": 0}
        ))

    def update_open_position(self, order_id, expected_last_time, updated_position):
        fields = {
            key: value for key, value in updated_position.items()
            if key not in ("_id", "order_id", "setup_id")
        }
        return self.db.paper_orders.update_one(
            {
                "order_id": order_id,
                "status": "open",
                "last_evaluated_candle_time": int(expected_last_time),
            },
            {"$set": fields},
        )

    def pending_paper_orders_for_symbol(self, symbol):
        return list(self.db.paper_orders.find(
            {"symbol": symbol, "status": "pending"}, {"_id": 0}
        ))

    def pending_paper_orders(self, setup_id):
        return list(self.db.paper_orders.find(
            {"setup_id": setup_id, "status": "pending"}, {"_id": 0}
        ))

    def get_or_create_entry_state(self, setup_id, direction):
        from strategy.entry_engine import EntryState

        self.db.entry_states.update_one(
            {"setup_id": setup_id},
            {"$setOnInsert": EntryState(setup_id, direction).to_document()},
            upsert=True,
        )
        document = self.db.entry_states.find_one({"setup_id": setup_id}, {"_id": 0})
        if document["direction"] != direction:
            raise ValueError("Persisted entry-state direction conflicts with CRT setup")
        return EntryState.from_document(document)

    def save_entry_state_event(self, state, event_id, event_type, event_time, details=None,
                               expected_stage=None):
        """Atomically persist a state snapshot and one idempotent event.

        When expected_stage is supplied, only one worker can advance that stage.
        """
        snapshot = state.to_document()
        query = {"setup_id": state.setup_id, "event_ids": {"$ne": event_id}}
        if expected_stage is not None:
            query["stage"] = expected_stage
        result = self.db.entry_states.update_one(
            query,
            {
                "$set": {
                    "direction": snapshot["direction"],
                    "stage": snapshot["stage"],
                    "stage_activated_at": snapshot.get("stage_activated_at"),
                    "fifteen_tbs": snapshot["fifteen_tbs"],
                    "traded": snapshot["traded"],
                    "events": snapshot["events"],
                    "signal": snapshot["signal"],
                },
                "$push": {
                    "event_log": {
                        "event_id": event_id,
                        "event_type": event_type,
                        "event_time": int(event_time),
                        "details": details or {},
                    }
                },
                "$addToSet": {"event_ids": event_id},
                "$inc": {"version": 1},
            },
        )
        return result.modified_count == 1

    def unfinished_entry_states_for_symbol(self, symbol):
        """Return unfinished state snapshots joined to their CRT expiry metadata."""
        stages = ["15m_primary", "5m_fallback_1", "5m_fallback_2"]
        states = list(self.db.entry_states.find(
            {"stage": {"$in": stages}, "traded": False}, {"_id": 0}
        ))
        result = []
        for state in states:
            setup = self.db.setups.find_one(
                {"setup_id": state["setup_id"], "symbol": symbol},
                {"_id": 0, "active_until": 1},
            )
            if setup:
                result.append({**state, "active_until": setup.get("active_until")})
        return result

    def has_manual_review_orders(self, setup_id):
        """Keep ambiguous fills visible; never auto-advance their entry stage."""
        return self.db.paper_orders.count_documents(
            {"setup_id": setup_id, "status": "manual_review"}
        ) > 0

    def entry_state_document(self, setup_id):
        return self.db.entry_states.find_one({"setup_id": setup_id}, {"_id": 0})

    def save_trade_once(self, trade_id, document):
        return self.db.trades.update_one(
            {"trade_id": trade_id},
            {"$setOnInsert": {"trade_id": trade_id, **document}},
            upsert=True,
        )

    def save_candles_once(self, symbol, timeframe, candles):
        if not candles:
            return 0
        operations = [
            UpdateOne(
                {"symbol": symbol, "timeframe": timeframe, "time": int(candle["time"])},
                {"$setOnInsert": {
                    "symbol": symbol,
                    "timeframe": timeframe,
                    **candle,
                }},
                upsert=True,
            )
            for candle in candles
        ]
        result = self.db.candles.bulk_write(operations, ordered=False)
        return result.upserted_count

    def candles_between(self, symbol, timeframe, start, end):
        return list(
            self.db.candles.find(
                {
                    "symbol": symbol,
                    "timeframe": timeframe,
                    "time": {"$gte": int(start), "$lt": int(end)},
                },
                {"_id": 0},
            ).sort("time", ASCENDING)
        )

    def latest_candle_time(self, symbol, timeframe):
        row = self.db.candles.find_one(
            {"symbol": symbol, "timeframe": timeframe},
            {"_id": 0, "time": 1},
            sort=[("time", -1)],
        )
        return int(row["time"]) if row else None

    def get_checkpoint(self, checkpoint_id):
        row = self.db.checkpoints.find_one(
            {"checkpoint_id": checkpoint_id}, {"_id": 0}
        )
        return row.get("last_processed_time") if row else None

    def set_checkpoint(self, checkpoint_id, last_processed_time):
        self.db.checkpoints.update_one(
            {"checkpoint_id": checkpoint_id},
            {"$max": {"last_processed_time": int(last_processed_time)}},
            upsert=True,
        )

    def recent_trades(self, limit=100):
        return list(
            self.db.trades.find({}, {"_id": 0})
            .sort("created_at", -1)
            .limit(limit)
        )


    def dashboard_snapshot(self, limit=200):
        """Read-only dashboard view of paper orders and the closed trade journal."""
        limit = max(1, min(int(limit), 500))
        pending = list(self.db.paper_orders.find(
            {"status": "pending"}, {"_id": 0}
        ).sort("confirmation_time", -1).limit(limit))
        opened = list(self.db.paper_orders.find(
            {"status": "open"}, {"_id": 0}
        ).sort("fill_time", -1).limit(limit))
        manual_review = list(self.db.paper_orders.find(
            {"status": "manual_review"}, {"_id": 0}
        ).sort("last_evaluated_candle_time", -1).limit(limit))
        closed = list(self.db.trades.find(
            {}, {"_id": 0}
        ).sort("closed_at", -1).limit(limit))
        # Strategy observations are separate from paper orders: a detected
        # setup or signal is not a trade and must never inflate trade counts.
        setups = list(self.db.setups.find(
            {}, {"_id": 0}
        ).sort("active_from", -1).limit(limit))
        tbs_candidates = list(self.db.tbs_candidates.find(
            {}, {"_id": 0}
        ).sort("time", -1).limit(limit))
        signal_candidates = list(self.db.signal_candidates.find(
            {}, {"_id": 0}
        ).sort("confirmation_time", -1).limit(limit))
        model1_diagnostics = list(self.db.model1_diagnostics.find(
            {}, {"_id": 0}
        ).sort("tbs_time", -1).limit(limit))
        # Entry-stage snapshots make the ordered 15M -> 5M fallback visible
        # without treating strategy state as an order or a trade.
        entry_states = list(self.db.entry_states.find(
            {}, {"_id": 0}
        ).sort("stage_activated_at", -1).limit(limit))
        sizing_candidates = list(self.db.sizing_candidates.find(
            {}, {"_id": 0}
        ).sort("confirmation_time", -1).limit(limit))

        totals = {}
        # Aggregate across the full journal, not only the latest 200 rows shown
        # in the table, so headline realized PnL remains a lifetime total.
        all_trades = self.db.trades.find(
            {}, {"_id": 0, "pnl_currency": 1, "net_pnl": 1,
                 "gross_pnl": 1, "total_fees": 1}
        )
        for trade in all_trades:
            currency = str(trade.get("pnl_currency") or "UNKNOWN")
            row = totals.setdefault(currency, {
                "trades": 0, "wins": 0, "losses": 0,
                "gross_pnl": 0.0, "fees": 0.0, "net_pnl": 0.0,
            })
            net = float(trade.get("net_pnl") or 0)
            row["trades"] += 1
            row["wins"] += int(net > 0)
            row["losses"] += int(net < 0)
            row["gross_pnl"] += float(trade.get("gross_pnl") or 0)
            row["fees"] += float(trade.get("total_fees") or 0)
            row["net_pnl"] += net
        return {
            "pending_orders": pending,
            "open_positions": opened,
            "closed_trades": closed,
            "manual_review": manual_review,
            "crt_setups": setups,
            "tbs_candidates": tbs_candidates,
            "model1_candidates": signal_candidates,
            "model1_diagnostics": model1_diagnostics,
            "entry_states": entry_states,
            "sizing_candidates": sizing_candidates,
            "summary": {
                "crt_setup_count": self.db.setups.count_documents({}),
                "tbs_candidate_count": self.db.tbs_candidates.count_documents({}),
                "model1_candidate_count": self.db.signal_candidates.count_documents({}),
                "model1_diagnostic_count": self.db.model1_diagnostics.count_documents({}),
                "entry_state_count": self.db.entry_states.count_documents({}),
                "sizing_candidate_count": self.db.sizing_candidates.count_documents({}),
                "pending_count": self.db.paper_orders.count_documents({"status": "pending"}),
                "open_count": self.db.paper_orders.count_documents({"status": "open"}),
                "closed_count": self.db.trades.count_documents({}),
                "manual_review_count": self.db.paper_orders.count_documents({"status": "manual_review"}),
                "pnl_by_currency": totals,
            },
        }

    def close(self):
        self.client.close()
