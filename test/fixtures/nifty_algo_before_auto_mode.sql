-- Written by origin/main at 7fd09cf (before Auto mode): NiftyStore.initialize(), then its own controls.
BEGIN TRANSACTION;
CREATE TABLE nifty_algo_account (
	user_id VARCHAR(255) NOT NULL, 
	equity NUMERIC(18, 4) NOT NULL, 
	available NUMERIC(18, 4) NOT NULL, 
	starting_day_equity NUMERIC(18, 4) NOT NULL, 
	realized_day NUMERIC(18, 4) NOT NULL, 
	day VARCHAR(10) NOT NULL, 
	daily_entries INTEGER NOT NULL, 
	reconciled INTEGER NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id)
);
INSERT INTO "nifty_algo_account" VALUES('trader',20000,20000,20000,0,'2026-12-31',0,1,'2026-12-31 09:58:24.232623');
CREATE TABLE nifty_algo_assessment_attempt (
	user_id VARCHAR(255) NOT NULL, 
	boundary INTEGER NOT NULL, 
	configuration_id VARCHAR(64) NOT NULL, 
	claim_id VARCHAR(32) NOT NULL, 
	owner VARCHAR(64) NOT NULL, 
	attempts INTEGER NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	next_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, boundary, configuration_id)
);
CREATE TABLE nifty_algo_calendar_version (
	id INTEGER NOT NULL, 
	user_id VARCHAR(255) NOT NULL, 
	year INTEGER NOT NULL, 
	segment VARCHAR(20) NOT NULL, 
	source_filename VARCHAR(255) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	uploader VARCHAR(255) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	entries JSON NOT NULL, 
	issues JSON NOT NULL, 
	audit JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	approved_at DATETIME, 
	approved_by VARCHAR(255), 
	supersedes_id INTEGER, 
	PRIMARY KEY (id)
);
INSERT INTO "nifty_algo_calendar_version" VALUES(1,'trader',2026,'NFO','fixture.csv','8a37aebf198d2448b2c8113627bf7d5f07812c0a2971e9f04221a25ca3a088cb','trader','APPROVED','[{"date": "2026-01-26", "name": "Republic Day (test fixture)"}]','[]','[{"at": "2026-12-31T09:58:24.191111+00:00", "actor": "trader", "action": "DRAFT_CREATED", "detail": {"sha256": "8a37aebf198d2448b2c8113627bf7d5f07812c0a2971e9f04221a25ca3a088cb"}}, {"at": "2026-12-31T09:58:24.200876+00:00", "actor": "trader", "action": "APPROVED", "detail": {"year": 2026, "segment": "NFO"}}]','2026-12-31 09:58:24.191111','2026-12-31 09:58:24.200876','trader',NULL);
CREATE TABLE nifty_algo_configuration (
	user_id VARCHAR(255) NOT NULL, 
	revision INTEGER NOT NULL, 
	configuration_id VARCHAR(64) NOT NULL, 
	configuration JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, revision)
);
INSERT INTO "nifty_algo_configuration" VALUES('trader',1,'990e684310fcaf15338f1a47b783e059bc9de3e069c4618b8bc656456a88ad3b','{"strategy_version": "3.7.0", "confidence_method": "five-indicator-v2-pinned", "virtual_capital": "20000", "atr_period": 20, "atr_multiplier": 2.0, "macd_fast": 12, "macd_slow": 26, "macd_signal": 9, "crossover_freshness": null, "macd_zero_required": true, "adx_period": 14, "adx_min": 25.0, "di_confirmation": false, "vwap_basis": "typical", "vwap_max_bps": 80.0, "pcr_kind": "OI", "pcr_expiry": null, "pcr_bull": 1.5, "pcr_bear": 1.0, "pcr_strike_window": 4, "pcr_max_age": 90, "pcr_max_skew_seconds": 5, "entry_timeframe": 5, "confirmation_timeframe": 15, "previous_candle_break": true, "volume_confirmation": true, "volume_lookback": 20, "selection": "ATM", "candidate_strike_window": 2, "delta_target": 0.5, "selector_weights": ["30", "25", "15", "20", "10"], "avoid_expiry_day": true, "max_spread_bps": 150.0, "min_volume": 1000, "quote_max_age": 5, "daily_loss_fraction": "0.015", "max_positions": 1, "max_lots": 3, "max_daily_entries": 1, "lot_score_thresholds": ["0", "40", "70"], "max_planned_loss": "400", "min_projected_net_reward": "350", "planned_loss_buffer": "10", "profit_lock_activation_net": "400", "profit_lock_floor_net": "350", "early_booking_min_net": "300", "early_booking_retrace_fraction": "0.30", "monthly_loss_limit": "2000", "monthly_profit_target": null, "premium_stop": "0.08", "target_min": "0.10", "target_max": "0.15", "trailing_candidates": ["1.5", "2.0"], "trailing_distance_points": "1.5", "trailing_activation_points": "1.5", "point_unit": "OPTION_PREMIUM", "brokerage": "20", "transaction_rate": "0.000355299", "gst_rate": "0.18", "stt_sell_rate": "0.0015", "stamp_buy_rate": "0.00003", "sebi_rate": "0.000001", "max_hold_minutes": 45, "technical_exit": true, "atr_exit_multiple": 2.0, "shadow_entry_after": "09:15:00", "entry_after": "10:30:00", "entry_before": "14:45:00", "exit_by": "15:10:00", "latency_ms": 250, "slippage_ticks": 1, "order_ttl_seconds": 10}','2026-12-31 09:58:24.148621');
INSERT INTO "nifty_algo_configuration" VALUES('trader',2,'ec19c62fcbe8174b3325bbd7275b1ca4a81570a9703d0e0e54c0c7c5c92f84a0','{"strategy_version": "3.7.0", "confidence_method": "five-indicator-v2-pinned", "virtual_capital": "20000", "atr_period": 20, "atr_multiplier": 2.0, "macd_fast": 12, "macd_slow": 26, "macd_signal": 9, "crossover_freshness": null, "macd_zero_required": true, "adx_period": 14, "adx_min": 30.0, "di_confirmation": false, "vwap_basis": "typical", "vwap_max_bps": 80.0, "pcr_kind": "OI", "pcr_expiry": null, "pcr_bull": 1.5, "pcr_bear": 1.0, "pcr_strike_window": 4, "pcr_max_age": 90, "pcr_max_skew_seconds": 5, "entry_timeframe": 5, "confirmation_timeframe": 15, "previous_candle_break": true, "volume_confirmation": true, "volume_lookback": 20, "selection": "ATM", "candidate_strike_window": 2, "delta_target": 0.5, "selector_weights": ["30", "25", "15", "20", "10"], "avoid_expiry_day": true, "max_spread_bps": 150.0, "min_volume": 1000, "quote_max_age": 5, "daily_loss_fraction": "0.015", "max_positions": 1, "max_lots": 3, "max_daily_entries": 1, "lot_score_thresholds": ["0", "40", "70"], "max_planned_loss": "900", "min_projected_net_reward": "350", "planned_loss_buffer": "10", "profit_lock_activation_net": "400", "profit_lock_floor_net": "350", "early_booking_min_net": "300", "early_booking_retrace_fraction": "0.30", "monthly_loss_limit": "2000", "monthly_profit_target": null, "premium_stop": "0.08", "target_min": "0.10", "target_max": "0.15", "trailing_candidates": ["1.5", "2.0"], "trailing_distance_points": "1.5", "trailing_activation_points": "1.5", "point_unit": "OPTION_PREMIUM", "brokerage": "20", "transaction_rate": "0.000355299", "gst_rate": "0.18", "stt_sell_rate": "0.0015", "stamp_buy_rate": "0.00003", "sebi_rate": "0.000001", "max_hold_minutes": 45, "technical_exit": true, "atr_exit_multiple": 2.0, "shadow_entry_after": "09:15:00", "entry_after": "10:30:00", "entry_before": "14:45:00", "exit_by": "15:10:00", "latency_ms": 250, "slippage_ticks": 1, "order_ttl_seconds": 10}','2026-12-31 09:58:24.213527');
INSERT INTO "nifty_algo_configuration" VALUES('second-user',1,'990e684310fcaf15338f1a47b783e059bc9de3e069c4618b8bc656456a88ad3b','{"strategy_version": "3.7.0", "confidence_method": "five-indicator-v2-pinned", "virtual_capital": "20000", "atr_period": 20, "atr_multiplier": 2.0, "macd_fast": 12, "macd_slow": 26, "macd_signal": 9, "crossover_freshness": null, "macd_zero_required": true, "adx_period": 14, "adx_min": 25.0, "di_confirmation": false, "vwap_basis": "typical", "vwap_max_bps": 80.0, "pcr_kind": "OI", "pcr_expiry": null, "pcr_bull": 1.5, "pcr_bear": 1.0, "pcr_strike_window": 4, "pcr_max_age": 90, "pcr_max_skew_seconds": 5, "entry_timeframe": 5, "confirmation_timeframe": 15, "previous_candle_break": true, "volume_confirmation": true, "volume_lookback": 20, "selection": "ATM", "candidate_strike_window": 2, "delta_target": 0.5, "selector_weights": ["30", "25", "15", "20", "10"], "avoid_expiry_day": true, "max_spread_bps": 150.0, "min_volume": 1000, "quote_max_age": 5, "daily_loss_fraction": "0.015", "max_positions": 1, "max_lots": 3, "max_daily_entries": 1, "lot_score_thresholds": ["0", "40", "70"], "max_planned_loss": "400", "min_projected_net_reward": "350", "planned_loss_buffer": "10", "profit_lock_activation_net": "400", "profit_lock_floor_net": "350", "early_booking_min_net": "300", "early_booking_retrace_fraction": "0.30", "monthly_loss_limit": "2000", "monthly_profit_target": null, "premium_stop": "0.08", "target_min": "0.10", "target_max": "0.15", "trailing_candidates": ["1.5", "2.0"], "trailing_distance_points": "1.5", "trailing_activation_points": "1.5", "point_unit": "OPTION_PREMIUM", "brokerage": "20", "transaction_rate": "0.000355299", "gst_rate": "0.18", "stt_sell_rate": "0.0015", "stamp_buy_rate": "0.00003", "sebi_rate": "0.000001", "max_hold_minutes": 45, "technical_exit": true, "atr_exit_multiple": 2.0, "shadow_entry_after": "09:15:00", "entry_after": "10:30:00", "entry_before": "14:45:00", "exit_by": "15:10:00", "latency_ms": 250, "slippage_ticks": 1, "order_ttl_seconds": 10}','2026-12-31 09:58:24.279534');
CREATE TABLE nifty_algo_cooldown (
	user_id VARCHAR(255) NOT NULL, 
	loss_session VARCHAR(10) NOT NULL, 
	cooldown_session VARCHAR(10), 
	loss_event_id INTEGER NOT NULL, 
	entry_order_id VARCHAR(64) NOT NULL, 
	realized_net NUMERIC(18, 4) NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, loss_session)
);
CREATE TABLE nifty_algo_decision (
	user_id VARCHAR(255) NOT NULL, 
	decision_id VARCHAR(64) NOT NULL, 
	payload JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, decision_id)
);
CREATE TABLE nifty_algo_depth_use (
	user_id VARCHAR(255) NOT NULL, 
	snapshot_id VARCHAR(128) NOT NULL, 
	quantity INTEGER NOT NULL, 
	PRIMARY KEY (user_id, snapshot_id)
);
CREATE TABLE nifty_algo_discord_bucket (
	user_id VARCHAR(255) NOT NULL, 
	destination VARCHAR(32) NOT NULL, 
	bucket VARCHAR(128) NOT NULL, 
	blocked_until DATETIME NOT NULL, 
	PRIMARY KEY (user_id, destination)
);
CREATE TABLE nifty_algo_discord_interaction (
	user_id VARCHAR(255) NOT NULL, 
	interaction_id VARCHAR(20) NOT NULL, 
	response JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, interaction_id)
);
CREATE TABLE nifty_algo_discord_report_request (
	user_id VARCHAR(255) NOT NULL, 
	interaction_id VARCHAR(20) NOT NULL, 
	application_id VARCHAR(20) NOT NULL, 
	token_encrypted VARCHAR(2048), 
	payload JSON NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	attempts INTEGER NOT NULL, 
	claim_token VARCHAR(32), 
	claimed_until DATETIME, 
	next_at DATETIME NOT NULL, 
	expires_at DATETIME NOT NULL, 
	result JSON, 
	PRIMARY KEY (user_id, interaction_id)
);
CREATE TABLE nifty_algo_discord_settings (
	user_id VARCHAR(255) NOT NULL, 
	application_id VARCHAR(20) NOT NULL, 
	revision INTEGER NOT NULL, 
	configuration JSON NOT NULL, 
	token_encrypted VARCHAR(1024) NOT NULL, 
	verified_revision INTEGER, 
	verification JSON, 
	rate_limit_until DATETIME, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id), 
	UNIQUE (application_id)
);
CREATE TABLE nifty_algo_event (
	id INTEGER NOT NULL, 
	user_id VARCHAR(255) NOT NULL, 
	kind VARCHAR(40) NOT NULL, 
	payload JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
INSERT INTO "nifty_algo_event" VALUES(1,'trader','configuration','{"revision": 2}','2026-12-31 09:58:24.213527');
INSERT INTO "nifty_algo_event" VALUES(2,'trader','start','{"revision": 3}','2026-12-31 09:58:24.243348');
INSERT INTO "nifty_algo_event" VALUES(3,'trader','pause','{"revision": 4}','2026-12-31 09:58:24.267367');
CREATE TABLE nifty_algo_execution_research (
	user_id VARCHAR(255) NOT NULL, 
	experiment_id VARCHAR(32) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	claim_token VARCHAR(32), 
	claimed_until DATETIME, 
	payload JSON, 
	sha256 VARCHAR(64), 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, experiment_id)
);
CREATE TABLE nifty_algo_exit_study (
	user_id VARCHAR(255) NOT NULL, 
	trade_id INTEGER NOT NULL, 
	payload JSON NOT NULL, 
	PRIMARY KEY (user_id, trade_id)
);
CREATE TABLE nifty_algo_incident_reminder (
	user_id VARCHAR(255) NOT NULL, 
	incident_id INTEGER NOT NULL, 
	stage INTEGER NOT NULL, 
	next_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, incident_id)
);
CREATE TABLE nifty_algo_mode (
	user_id VARCHAR(255) NOT NULL, 
	mode VARCHAR(8) NOT NULL, 
	revision INTEGER NOT NULL, 
	history JSON NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id)
);
INSERT INTO "nifty_algo_mode" VALUES('trader','PAPER',1,'[]','2026-12-31 09:58:24.148621');
INSERT INTO "nifty_algo_mode" VALUES('second-user','PAPER',1,'[]','2026-12-31 09:58:24.279534');
CREATE TABLE nifty_algo_month (
	user_id VARCHAR(255) NOT NULL, 
	month VARCHAR(7) NOT NULL, 
	realized_net NUMERIC(18, 4) NOT NULL, 
	loss_locked_at DATETIME, 
	profit_locked_at DATETIME, 
	lock_detail JSON NOT NULL, 
	milestone_report_ids JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, month)
);
CREATE TABLE nifty_algo_notification_attempt (
	id INTEGER NOT NULL, 
	user_id VARCHAR(255) NOT NULL, 
	delivery_id INTEGER NOT NULL, 
	attempt INTEGER NOT NULL, 
	result JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (delivery_id, attempt)
);
CREATE TABLE nifty_algo_notification_cursor (
	user_id VARCHAR(255) NOT NULL, 
	event_id INTEGER NOT NULL, 
	PRIMARY KEY (user_id)
);
CREATE TABLE nifty_algo_notification_delivery (
	id INTEGER NOT NULL, 
	user_id VARCHAR(255) NOT NULL, 
	event_id INTEGER NOT NULL, 
	destination VARCHAR(24) NOT NULL, 
	envelope JSON NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	attempts INTEGER NOT NULL, 
	next_at DATETIME NOT NULL, 
	claim_token VARCHAR(32), 
	claimed_until DATETIME, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (user_id, event_id, destination)
);
CREATE TABLE nifty_algo_notification_digest (
	user_id VARCHAR(255) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	cursor INTEGER NOT NULL, 
	next_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, kind)
);
CREATE TABLE nifty_algo_notification_worker (
	user_id VARCHAR(255) NOT NULL, 
	owner VARCHAR(32) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	heartbeat_at DATETIME NOT NULL, 
	expires_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id)
);
CREATE TABLE nifty_algo_opportunity (
	user_id VARCHAR(255) NOT NULL, 
	opportunity_id VARCHAR(64) NOT NULL, 
	candle_end DATETIME NOT NULL, 
	direction VARCHAR(2) NOT NULL, 
	configuration_id VARCHAR(64) NOT NULL, 
	decision_id VARCHAR(64), 
	status VARCHAR(16) NOT NULL, 
	outcome VARCHAR(32), 
	deadline DATETIME NOT NULL, 
	payload JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	closed_at DATETIME, 
	PRIMARY KEY (user_id, opportunity_id)
);
CREATE TABLE nifty_algo_order (
	user_id VARCHAR(255) NOT NULL, 
	order_id VARCHAR(64) NOT NULL, 
	intent_id VARCHAR(128) NOT NULL, 
	side VARCHAR(4) NOT NULL, 
	symbol VARCHAR(64) NOT NULL, 
	token VARCHAR(32) NOT NULL, 
	quantity INTEGER NOT NULL, 
	status VARCHAR(12) NOT NULL, 
	reason VARCHAR(64) NOT NULL, 
	price NUMERIC(18, 4), 
	fees NUMERIC(18, 4), 
	payload JSON NOT NULL, 
	eligible_at DATETIME NOT NULL, 
	expires_at DATETIME NOT NULL, 
	created_at DATETIME NOT NULL, 
	resolved_at DATETIME, 
	PRIMARY KEY (user_id, order_id), 
	UNIQUE (user_id, intent_id)
);
CREATE TABLE nifty_algo_position (
	user_id VARCHAR(255) NOT NULL, 
	token VARCHAR(32) NOT NULL, 
	symbol VARCHAR(64) NOT NULL, 
	instrument JSON NOT NULL, 
	quantity INTEGER NOT NULL, 
	entry_price NUMERIC(18, 4) NOT NULL, 
	entry_order_id VARCHAR(64) NOT NULL, 
	highest NUMERIC(18, 4) NOT NULL, 
	opened_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, token)
);
CREATE TABLE nifty_algo_protection (
	user_id VARCHAR(255) NOT NULL, 
	token VARCHAR(32) NOT NULL, 
	payload JSON NOT NULL, 
	PRIMARY KEY (user_id, token)
);
CREATE TABLE nifty_algo_recording_archive (
	user_id VARCHAR(255) NOT NULL, 
	recording_id VARCHAR(32) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	path VARCHAR(255) NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, recording_id)
);
CREATE TABLE nifty_algo_report (
	id INTEGER NOT NULL, 
	user_id VARCHAR(255) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	variant VARCHAR(16) NOT NULL, 
	period_key VARCHAR(32) NOT NULL, 
	path VARCHAR(255), 
	sha256 VARCHAR(64), 
	size_bytes INTEGER, 
	generation_status VARCHAR(12) NOT NULL, 
	generation_attempts INTEGER NOT NULL, 
	generation_error_type VARCHAR(64), 
	delivery_status VARCHAR(16) NOT NULL, 
	attempts INTEGER NOT NULL, 
	next_attempt_at DATETIME, 
	last_error_type VARCHAR(64), 
	claim_token VARCHAR(32), 
	claimed_until DATETIME, 
	summary JSON NOT NULL, 
	generated_at DATETIME, 
	sent_at DATETIME, 
	created_at DATETIME NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (user_id, kind, period_key)
);
CREATE TABLE nifty_algo_report_scan (
	user_id VARCHAR(255) NOT NULL, 
	next_day VARCHAR(10) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id)
);
CREATE TABLE nifty_algo_report_scan_block (
	user_id VARCHAR(255) NOT NULL, 
	day VARCHAR(10) NOT NULL, 
	reason VARCHAR(40) NOT NULL, 
	created_at DATETIME NOT NULL, 
	last_checked_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, day)
);
CREATE TABLE nifty_algo_research_capture (
	user_id VARCHAR(255) NOT NULL, 
	recording_id VARCHAR(32) NOT NULL, 
	payload JSON, 
	sha256 VARCHAR(64), 
	PRIMARY KEY (user_id, recording_id)
);
CREATE TABLE nifty_algo_research_experiment (
	user_id VARCHAR(255) NOT NULL, 
	id VARCHAR(32) NOT NULL, 
	created_at DATETIME NOT NULL, 
	snapshot JSON NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	PRIMARY KEY (user_id, id)
);
CREATE TABLE nifty_algo_research_notification_seen (
	user_id VARCHAR(255) NOT NULL, 
	opportunity_id VARCHAR(64) NOT NULL, 
	PRIMARY KEY (user_id, opportunity_id)
);
CREATE TABLE nifty_algo_research_observation (
	user_id VARCHAR(255) NOT NULL, 
	recording_id VARCHAR(32) NOT NULL, 
	sequence INTEGER NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	available_at DATETIME NOT NULL, 
	payload JSON NOT NULL, 
	PRIMARY KEY (user_id, recording_id, sequence), 
	UNIQUE (user_id, recording_id, sha256)
);
CREATE TABLE nifty_algo_research_recording (
	user_id VARCHAR(255) NOT NULL, 
	id VARCHAR(32) NOT NULL, 
	status VARCHAR(16) NOT NULL, 
	starts_at DATETIME NOT NULL, 
	ends_at DATETIME NOT NULL, 
	last_available_at DATETIME, 
	count INTEGER NOT NULL, 
	size_bytes INTEGER NOT NULL, 
	max_observations INTEGER NOT NULL, 
	configuration_id VARCHAR(64) NOT NULL, 
	configuration JSON NOT NULL, 
	content_sha256 VARCHAR(64) NOT NULL, 
	sealed_at DATETIME, 
	PRIMARY KEY (user_id, id)
);
CREATE TABLE nifty_algo_research_result (
	user_id VARCHAR(255) NOT NULL, 
	experiment_id VARCHAR(32) NOT NULL, 
	payload JSON NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id, experiment_id)
);
CREATE TABLE nifty_algo_research_sample (
	user_id VARCHAR(255) NOT NULL, 
	recording_id VARCHAR(32) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	PRIMARY KEY (user_id, recording_id, sha256)
);
CREATE TABLE nifty_algo_runner (
	user_id VARCHAR(255) NOT NULL, 
	owner VARCHAR(64) NOT NULL, 
	expires_at DATETIME NOT NULL, 
	payload JSON NOT NULL, 
	PRIMARY KEY (user_id)
);
CREATE TABLE nifty_algo_safety_incident (
	id INTEGER NOT NULL, 
	user_id VARCHAR(255) NOT NULL, 
	incident_key VARCHAR(128) NOT NULL, 
	mode VARCHAR(12) NOT NULL, 
	code VARCHAR(64) NOT NULL, 
	severity VARCHAR(12) NOT NULL, 
	status VARCHAR(20) NOT NULL, 
	revision INTEGER NOT NULL, 
	created_at DATETIME NOT NULL, 
	acknowledged_at DATETIME, 
	acknowledged_by VARCHAR(255), 
	PRIMARY KEY (id), 
	UNIQUE (user_id, incident_key)
);
CREATE TABLE nifty_algo_shadow_event (
	id INTEGER NOT NULL, 
	user_id VARCHAR(255) NOT NULL, 
	shadow_id INTEGER NOT NULL, 
	kind VARCHAR(40) NOT NULL, 
	payload JSON NOT NULL, 
	created_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE TABLE nifty_algo_shadow_notification_cursor (
	user_id VARCHAR(255) NOT NULL, 
	event_id INTEGER NOT NULL, 
	next_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id)
);
CREATE TABLE nifty_algo_shadow_position (
	id INTEGER NOT NULL, 
	user_id VARCHAR(255) NOT NULL, 
	shadow_key VARCHAR(160) NOT NULL, 
	kind VARCHAR(12) NOT NULL, 
	status VARCHAR(32) NOT NULL, 
	active_slot INTEGER, 
	additive INTEGER NOT NULL, 
	decision_id VARCHAR(64), 
	primary_entry_order_id VARCHAR(64), 
	token VARCHAR(32) NOT NULL, 
	symbol VARCHAR(64) NOT NULL, 
	instrument JSON NOT NULL, 
	quantity INTEGER NOT NULL, 
	entry_price NUMERIC(18, 4) NOT NULL, 
	entry_fees NUMERIC(18, 4) NOT NULL, 
	protection JSON NOT NULL, 
	exit_price NUMERIC(18, 4), 
	exit_fees NUMERIC(18, 4), 
	gross NUMERIC(18, 4), 
	net NUMERIC(18, 4), 
	exit_reason VARCHAR(64), 
	valuation VARCHAR(20), 
	session VARCHAR(10) NOT NULL, 
	opened_at DATETIME NOT NULL, 
	closed_at DATETIME, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (user_id, shadow_key), 
	UNIQUE (user_id, active_slot)
);
CREATE TABLE nifty_algo_state (
	user_id VARCHAR(255) NOT NULL, 
	revision INTEGER NOT NULL, 
	state VARCHAR(30) NOT NULL, 
	killed INTEGER NOT NULL, 
	daily_locked INTEGER NOT NULL, 
	configuration JSON NOT NULL, 
	configuration_id VARCHAR(64) NOT NULL, 
	updated_at DATETIME NOT NULL, 
	PRIMARY KEY (user_id)
);
INSERT INTO "nifty_algo_state" VALUES('trader',4,'PAUSED',0,0,'{"strategy_version": "3.7.0", "confidence_method": "five-indicator-v2-pinned", "virtual_capital": "20000", "atr_period": 20, "atr_multiplier": 2.0, "macd_fast": 12, "macd_slow": 26, "macd_signal": 9, "crossover_freshness": null, "macd_zero_required": true, "adx_period": 14, "adx_min": 30.0, "di_confirmation": false, "vwap_basis": "typical", "vwap_max_bps": 80.0, "pcr_kind": "OI", "pcr_expiry": null, "pcr_bull": 1.5, "pcr_bear": 1.0, "pcr_strike_window": 4, "pcr_max_age": 90, "pcr_max_skew_seconds": 5, "entry_timeframe": 5, "confirmation_timeframe": 15, "previous_candle_break": true, "volume_confirmation": true, "volume_lookback": 20, "selection": "ATM", "candidate_strike_window": 2, "delta_target": 0.5, "selector_weights": ["30", "25", "15", "20", "10"], "avoid_expiry_day": true, "max_spread_bps": 150.0, "min_volume": 1000, "quote_max_age": 5, "daily_loss_fraction": "0.015", "max_positions": 1, "max_lots": 3, "max_daily_entries": 1, "lot_score_thresholds": ["0", "40", "70"], "max_planned_loss": "900", "min_projected_net_reward": "350", "planned_loss_buffer": "10", "profit_lock_activation_net": "400", "profit_lock_floor_net": "350", "early_booking_min_net": "300", "early_booking_retrace_fraction": "0.30", "monthly_loss_limit": "2000", "monthly_profit_target": null, "premium_stop": "0.08", "target_min": "0.10", "target_max": "0.15", "trailing_candidates": ["1.5", "2.0"], "trailing_distance_points": "1.5", "trailing_activation_points": "1.5", "point_unit": "OPTION_PREMIUM", "brokerage": "20", "transaction_rate": "0.000355299", "gst_rate": "0.18", "stt_sell_rate": "0.0015", "stamp_buy_rate": "0.00003", "sebi_rate": "0.000001", "max_hold_minutes": 45, "technical_exit": true, "atr_exit_multiple": 2.0, "shadow_entry_after": "09:15:00", "entry_after": "10:30:00", "entry_before": "14:45:00", "exit_by": "15:10:00", "latency_ms": 250, "slippage_ticks": 1, "order_ttl_seconds": 10}','ec19c62fcbe8174b3325bbd7275b1ca4a81570a9703d0e0e54c0c7c5c92f84a0','2026-12-31 09:58:24.267367');
INSERT INTO "nifty_algo_state" VALUES('second-user',1,'PAUSED',0,0,'{"strategy_version": "3.7.0", "confidence_method": "five-indicator-v2-pinned", "virtual_capital": "20000", "atr_period": 20, "atr_multiplier": 2.0, "macd_fast": 12, "macd_slow": 26, "macd_signal": 9, "crossover_freshness": null, "macd_zero_required": true, "adx_period": 14, "adx_min": 25.0, "di_confirmation": false, "vwap_basis": "typical", "vwap_max_bps": 80.0, "pcr_kind": "OI", "pcr_expiry": null, "pcr_bull": 1.5, "pcr_bear": 1.0, "pcr_strike_window": 4, "pcr_max_age": 90, "pcr_max_skew_seconds": 5, "entry_timeframe": 5, "confirmation_timeframe": 15, "previous_candle_break": true, "volume_confirmation": true, "volume_lookback": 20, "selection": "ATM", "candidate_strike_window": 2, "delta_target": 0.5, "selector_weights": ["30", "25", "15", "20", "10"], "avoid_expiry_day": true, "max_spread_bps": 150.0, "min_volume": 1000, "quote_max_age": 5, "daily_loss_fraction": "0.015", "max_positions": 1, "max_lots": 3, "max_daily_entries": 1, "lot_score_thresholds": ["0", "40", "70"], "max_planned_loss": "400", "min_projected_net_reward": "350", "planned_loss_buffer": "10", "profit_lock_activation_net": "400", "profit_lock_floor_net": "350", "early_booking_min_net": "300", "early_booking_retrace_fraction": "0.30", "monthly_loss_limit": "2000", "monthly_profit_target": null, "premium_stop": "0.08", "target_min": "0.10", "target_max": "0.15", "trailing_candidates": ["1.5", "2.0"], "trailing_distance_points": "1.5", "trailing_activation_points": "1.5", "point_unit": "OPTION_PREMIUM", "brokerage": "20", "transaction_rate": "0.000355299", "gst_rate": "0.18", "stt_sell_rate": "0.0015", "stamp_buy_rate": "0.00003", "sebi_rate": "0.000001", "max_hold_minutes": 45, "technical_exit": true, "atr_exit_multiple": 2.0, "shadow_entry_after": "09:15:00", "entry_after": "10:30:00", "entry_before": "14:45:00", "exit_by": "15:10:00", "latency_ms": 250, "slippage_ticks": 1, "order_ttl_seconds": 10}','990e684310fcaf15338f1a47b783e059bc9de3e069c4618b8bc656456a88ad3b','2026-12-31 09:58:24.279534');
CREATE TABLE nifty_algo_trade (
	id INTEGER NOT NULL, 
	user_id VARCHAR(255) NOT NULL, 
	entry_order_id VARCHAR(64) NOT NULL, 
	exit_order_id VARCHAR(64) NOT NULL, 
	symbol VARCHAR(64) NOT NULL, 
	quantity INTEGER NOT NULL, 
	entry_price NUMERIC(18, 4) NOT NULL, 
	exit_price NUMERIC(18, 4) NOT NULL, 
	gross NUMERIC(18, 4) NOT NULL, 
	fees NUMERIC(18, 4) NOT NULL, 
	net NUMERIC(18, 4) NOT NULL, 
	reason VARCHAR(64) NOT NULL, 
	opened_at DATETIME NOT NULL, 
	closed_at DATETIME NOT NULL, 
	PRIMARY KEY (id)
);
CREATE INDEX ix_nifty_event_report ON nifty_algo_event (user_id, kind, created_at);
CREATE INDEX ix_nifty_algo_event_user_id ON nifty_algo_event (user_id);
CREATE INDEX ix_nifty_safety_open ON nifty_algo_safety_incident (user_id, mode, severity, status);
CREATE INDEX ix_nifty_notification_due ON nifty_algo_notification_delivery (user_id, status, next_at);
CREATE INDEX ix_nifty_algo_notification_attempt_user_id ON nifty_algo_notification_attempt (user_id);
CREATE INDEX ix_nifty_algo_calendar_version_user_id ON nifty_algo_calendar_version (user_id);
CREATE INDEX ix_nifty_algo_decision_created_at ON nifty_algo_decision (created_at);
CREATE INDEX ix_nifty_algo_trade_user_id ON nifty_algo_trade (user_id);
CREATE INDEX ix_nifty_algo_shadow_position_user_id ON nifty_algo_shadow_position (user_id);
CREATE INDEX ix_nifty_algo_shadow_event_user_id ON nifty_algo_shadow_event (user_id);
CREATE INDEX ix_nifty_algo_report_user_id ON nifty_algo_report (user_id);
COMMIT;
