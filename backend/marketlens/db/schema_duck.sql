-- Market Lens analytics store (DuckDB).
-- Rules (see CLAUDE.md): identity by ISIN; missing data is NULL, never 0; every fact carries
-- source, retrieved_at, period, unit, basis and status; stored values are never silently
-- overwritten (see *_revisions); malformed rows go to quarantine.

CREATE TABLE IF NOT EXISTS securities (
    isin            VARCHAR PRIMARY KEY,
    nse_symbol      VARCHAR,
    bse_code        VARCHAR,
    bse_symbol      VARCHAR,
    name            VARCHAR,
    series          VARCHAR,
    listing_date    DATE,
    face_value      DOUBLE,
    instrument      VARCHAR DEFAULT 'equity',      -- equity | etf | reit | invit | sme
    status          VARCHAR DEFAULT 'active',      -- active | inactive (not seen in recent bhavcopies)
    industry        VARCHAR,                       -- NSE index-list industry (macro level)
    sector          VARCHAR,                       -- sector from the finer classification source
    sub_industry    VARCHAR,                       -- finer industry (used for peers) when a source provides it
    summary         VARCHAR,                       -- business description from the source, attributed
    website         VARCHAR,
    classification_source VARCHAR,
    is_financial    BOOLEAN,                       -- bank / NBFC / insurer: different statements + metrics
    financial_kind  VARCHAR,                       -- bank | nbfc | insurance | other_financial | NULL
    first_seen      DATE,
    last_seen       DATE,
    source          VARCHAR,
    retrieved_at    TIMESTAMP
);

CREATE TABLE IF NOT EXISTS symbol_history (
    isin       VARCHAR,
    exchange   VARCHAR,
    symbol     VARCHAR,
    first_date DATE,
    last_date  DATE,
    PRIMARY KEY (isin, exchange, symbol)
);

-- ISINs change on face-value splits/consolidations. Older ISINs map to the current one.
CREATE TABLE IF NOT EXISTS isin_aliases (
    old_isin   VARCHAR PRIMARY KEY,
    isin       VARCHAR,
    changed_on DATE,
    basis      VARCHAR
);

CREATE TABLE IF NOT EXISTS index_members (
    index_name   VARCHAR,
    isin         VARCHAR,
    symbol       VARCHAR,
    company_name VARCHAR,
    industry     VARCHAR,
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    PRIMARY KEY (index_name, isin)
);

-- Unadjusted daily bars exactly as the exchange published them.
CREATE TABLE IF NOT EXISTS price_bars (
    isin         VARCHAR,
    exchange     VARCHAR,          -- NSE | BSE
    date         DATE,
    symbol       VARCHAR,
    series       VARCHAR,
    open         DOUBLE,
    high         DOUBLE,
    low          DOUBLE,
    close        DOUBLE,
    last         DOUBLE,
    prev_close   DOUBLE,
    volume       BIGINT,
    turnover     DOUBLE,           -- INR
    trades       BIGINT,
    deliv_qty    BIGINT,           -- NULL when the exchange did not publish delivery for the row
    deliv_pct    DOUBLE,
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    status       VARCHAR DEFAULT 'reported',
    PRIMARY KEY (isin, exchange, date)
);

CREATE TABLE IF NOT EXISTS price_bar_revisions (
    isin       VARCHAR,
    exchange   VARCHAR,
    date       DATE,
    field      VARCHAR,
    old_value  DOUBLE,
    new_value  DOUBLE,
    old_source VARCHAR,
    new_source VARCHAR,
    revised_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS index_bars (
    index_name   VARCHAR,
    date         DATE,
    open         DOUBLE,
    high         DOUBLE,
    low          DOUBLE,
    close        DOUBLE,
    volume       DOUBLE,
    turnover_cr  DOUBLE,
    pe           DOUBLE,
    pb           DOUBLE,
    div_yield    DOUBLE,
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    status       VARCHAR DEFAULT 'reported',
    PRIMARY KEY (index_name, date)
);

-- Shares outstanding and market cap as published daily by NSE.
CREATE TABLE IF NOT EXISTS mcap_daily (
    isin         VARCHAR,
    date         DATE,
    symbol       VARCHAR,
    shares       DOUBLE,
    face_value   DOUBLE,
    close        DOUBLE,
    market_cap   DOUBLE,           -- INR
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    PRIMARY KEY (isin, date)
);

CREATE TABLE IF NOT EXISTS corporate_actions (
    isin            VARCHAR,
    ex_date         DATE,
    purpose_raw     VARCHAR,
    symbol          VARCHAR,
    exchange        VARCHAR,
    series          VARCHAR,
    record_date     DATE,
    action_type     VARCHAR,       -- split | consolidation | bonus | dividend | rights | buyback | demerger | other
    ratio_num       DOUBLE,        -- bonus/rights: new shares
    ratio_den       DOUBLE,        -- bonus/rights: per held shares
    face_from       DOUBLE,
    face_to         DOUBLE,
    dividend_amount DOUBLE,        -- INR per share (sum when a filing declares several)
    factor          DOUBLE,        -- multiply earlier prices by this (NULL = no price adjustment applied)
    factor_basis    VARCHAR,       -- parsed | exchange_prev_close | manual
    source          VARCHAR,
    retrieved_at    TIMESTAMP,
    status          VARCHAR DEFAULT 'reported',
    adj_ex_date     DATE,          -- session from which earlier prices are adjusted (NULL = not applied)
    adj_note        VARCHAR,       -- why it was or was not applied (dates checked against the closes)
    PRIMARY KEY (isin, ex_date, purpose_raw)
);

-- Changes to a stored corporate action (a re-read of the exchange text, or a change in whether and
-- from when it adjusts prices). Nothing in corporate_actions is changed without a row here.
CREATE TABLE IF NOT EXISTS corporate_action_revisions (
    isin        VARCHAR,
    ex_date     DATE,
    purpose_raw VARCHAR,
    field       VARCHAR,
    old_value   VARCHAR,
    new_value   VARCHAR,
    reason      VARCHAR,
    revised_at  TIMESTAMP
);

-- Derived: cumulative backward factor that applies to bars dated before ex_date.
CREATE TABLE IF NOT EXISTS adjustment_factors (
    isin       VARCHAR,
    ex_date    DATE,
    factor     DOUBLE,
    cum_factor DOUBLE,
    PRIMARY KEY (isin, ex_date)
);

CREATE TABLE IF NOT EXISTS board_meetings (
    symbol       VARCHAR,
    isin         VARCHAR,
    meeting_date DATE,
    purpose      VARCHAR,
    source       VARCHAR,
    published_on DATE,
    retrieved_at TIMESTAMP,
    PRIMARY KEY (symbol, meeting_date, purpose)
);

-- Long-format fundamentals. Monetary values are INR crore unless `unit` says otherwise.
CREATE TABLE IF NOT EXISTS fundamentals (
    isin           VARCHAR,
    basis          VARCHAR,        -- C consolidated | S standalone
    period_type    VARCHAR,        -- A annual | Q quarterly
    period_end     DATE,
    line_item      VARCHAR,        -- canonical key, see calc/catalogue.py LINE_ITEMS
    source         VARCHAR,        -- nse_xbrl | bse_xbrl | import:screener | import:file | yahoo | demo
    value          DECIMAL(28, 6),
    unit           VARCHAR,        -- INR_CR | INR | COUNT | PCT
    currency       VARCHAR DEFAULT 'INR',
    months         INTEGER,        -- length of the period in months (3, 12, or odd years)
    fiscal_year    INTEGER,
    fiscal_quarter INTEGER,
    source_ref     VARCHAR,        -- file name or URL the number came from
    retrieved_at   TIMESTAMP,
    filed_at       TIMESTAMP,      -- when it became public
    filed_at_basis VARCHAR,        -- exchange | estimated_lag
    status         VARCHAR,        -- reported | adjusted | estimated | imported | demo
    PRIMARY KEY (isin, basis, period_type, period_end, line_item, source)
);

CREATE TABLE IF NOT EXISTS fundamental_revisions (
    isin        VARCHAR,
    basis       VARCHAR,
    period_type VARCHAR,
    period_end  DATE,
    line_item   VARCHAR,
    source      VARCHAR,
    old_value   DECIMAL(28, 6),
    new_value   DECIMAL(28, 6),
    old_ref     VARCHAR,
    new_ref     VARCHAR,
    revised_at  TIMESTAMP
);

-- Breakdowns reported alongside the statements: business segments (revenue, result, assets,
-- liabilities) and schedules such as the items inside "other expenses". Same provenance as facts.
CREATE TABLE IF NOT EXISTS fundamental_details (
    isin           VARCHAR,
    basis          VARCHAR,        -- C | S
    period_type    VARCHAR,        -- A | Q
    period_end     DATE,
    dimension      VARCHAR,        -- segment_revenue | segment_result | segment_assets | segment_liabilities |
                                   -- other_expenses | other_operating_revenue
    member         VARCHAR,        -- the name the company gave the segment or schedule line
    source         VARCHAR,
    value          DECIMAL(28, 6),
    unit           VARCHAR,
    currency       VARCHAR DEFAULT 'INR',
    months         INTEGER,
    source_ref     VARCHAR,
    retrieved_at   TIMESTAMP,
    filed_at       TIMESTAMP,      -- exchange broadcast time, IST wall clock
    filed_at_basis VARCHAR,
    status         VARCHAR,
    PRIMARY KEY (isin, basis, period_type, period_end, dimension, member, source)
);

-- Every results filing seen in an exchange listing: what it covers, when it became public
-- (IST wall clock), where the XBRL file is, and whether it has been parsed.
CREATE TABLE IF NOT EXISTS result_filings (
    isin           VARCHAR,
    symbol         VARCHAR,
    basis          VARCHAR,        -- C | S
    period_type    VARCHAR,        -- Q | A (as the exchange listed it)
    period_start   DATE,
    period_end     DATE,
    seq            VARCHAR,        -- the exchange's sequence number for the filing
    audited        VARCHAR,
    format         VARCHAR,        -- general | bank | nbfc | insurance | unknown
    filed_at       TIMESTAMP,
    xbrl_file      VARCHAR,        -- file name on the archive host; NULL when the exchange holds no XBRL
    listing        VARCHAR,        -- nse_results | nse_integrated
    detail_params  VARCHAR,        -- JSON: what the exchange's results viewer needs for filings without XBRL
    status         VARCHAR,        -- listed | loaded | no_xbrl | unsupported (a layout we do not read) | rejected (failed a check) | error
    message        VARCHAR,
    parser_version INTEGER,
    facts          INTEGER,
    retrieved_at   TIMESTAMP,
    loaded_at      TIMESTAMP,
    PRIMARY KEY (isin, basis, period_type, period_end, seq)
);

-- Shareholding pattern by category, one row per company, quarter and category. pct is % of all shares.
CREATE TABLE IF NOT EXISTS shareholding (
    isin         VARCHAR,
    period_end   DATE,
    category     VARCHAR,          -- see providers/xbrl.py SHP_CATEGORIES
    source       VARCHAR,          -- nse_shp_xbrl | nse_shp_listing | import
    holders      BIGINT,
    shares       DOUBLE,
    pct          DOUBLE,
    source_ref   VARCHAR,
    retrieved_at TIMESTAMP,
    filed_at     TIMESTAMP,        -- exchange broadcast time, IST wall clock
    status       VARCHAR DEFAULT 'reported',
    PRIMARY KEY (isin, period_end, category, source)
);

CREATE TABLE IF NOT EXISTS shareholding_revisions (
    isin       VARCHAR,
    period_end DATE,
    category   VARCHAR,
    source     VARCHAR,
    field      VARCHAR,
    old_value  DOUBLE,
    new_value  DOUBLE,
    revised_at TIMESTAMP
);

-- Shareholders a filing names individually (promoter entities; public holders above 1%).
CREATE TABLE IF NOT EXISTS named_holders (
    isin         VARCHAR,
    period_end   DATE,
    holder_group VARCHAR,          -- promoter | public
    name         VARCHAR,
    shares       DOUBLE,
    pct          DOUBLE,
    source       VARCHAR,
    source_ref   VARCHAR,
    retrieved_at TIMESTAMP,
    PRIMARY KEY (isin, period_end, holder_group, name)
);

-- Promoter shares pledged or otherwise encumbered, as disclosed to the exchange.
CREATE TABLE IF NOT EXISTS promoter_pledge (
    isin                 VARCHAR,
    as_of                DATE,     -- the shareholding quarter the disclosure refers to
    source               VARCHAR,
    promoter_pct         DOUBLE,   -- promoter holding, % of all shares
    promoter_shares      DOUBLE,
    total_shares         DOUBLE,
    pledged_shares       DOUBLE,   -- promoter shares pledged or otherwise encumbered
    pledged_pct_promoter DOUBLE,   -- pledged shares as % of promoter holding
    pledged_pct_total    DOUBLE,   -- pledged shares as % of all shares
    demat_pledged_shares DOUBLE,   -- shares pledged in the depository by ANY holder (not only promoters)
    demat_pledged_pct    DOUBLE,   -- ... as % of all shares
    broadcast_at         TIMESTAMP,
    retrieved_at         TIMESTAMP,
    status               VARCHAR DEFAULT 'reported',
    PRIMARY KEY (isin, as_of, source)
);

-- Exchange announcements. Text is the exchange's own subject line and description; nothing is summarised.
CREATE TABLE IF NOT EXISTS announcements (
    id             VARCHAR PRIMARY KEY,   -- source:sequence id
    isin           VARCHAR,
    symbol         VARCHAR,
    company        VARCHAR,
    subject        VARCHAR,
    text           VARCHAR,
    category       VARCHAR,               -- results | board_meeting | dividend | rating | auditor | concall | ...
    broadcast_at   TIMESTAMP,             -- IST wall clock
    attachment_url VARCHAR,
    source         VARCHAR,
    retrieved_at   TIMESTAMP
);

CREATE TABLE IF NOT EXISTS credit_ratings (
    id           VARCHAR PRIMARY KEY,
    isin         VARCHAR,
    symbol       VARCHAR,
    company      VARCHAR,
    agency       VARCHAR,
    rating       VARCHAR,
    action       VARCHAR,                 -- as disclosed: New | Reaffirm | Upgrade | Downgrade | Other ...
    outlook      VARCHAR,
    rated_on     DATE,
    broadcast_at TIMESTAMP,
    source       VARCHAR,
    retrieved_at TIMESTAMP
);

-- News headlines from RSS feeds: headline, publisher, time and link only.
CREATE TABLE IF NOT EXISTS news_items (
    id           VARCHAR PRIMARY KEY,     -- hash of the link
    isin         VARCHAR,                 -- NULL for market-wide feeds
    title        VARCHAR,
    link         VARCHAR,
    publisher    VARCHAR,
    published_at TIMESTAMP,               -- UTC
    feed         VARCHAR,
    retrieved_at TIMESTAMP
);

-- Scorecard building blocks, rebuilt with the screener snapshot: each input's value and its
-- percentile among the company's peer group. Pillar scores are these percentiles weighted by my weights.
CREATE TABLE IF NOT EXISTS score_inputs (
    isin       VARCHAR,
    pillar     VARCHAR,
    input      VARCHAR,
    value      DOUBLE,
    percentile DOUBLE,                    -- 0-100, higher is better after direction is applied
    peer_group VARCHAR,
    peer_count INTEGER,
    PRIMARY KEY (isin, pillar, input)
);

CREATE TABLE IF NOT EXISTS source_priority (
    source   VARCHAR PRIMARY KEY,
    priority INTEGER
);

CREATE SEQUENCE IF NOT EXISTS quarantine_seq;
CREATE TABLE IF NOT EXISTS quarantine (
    id         BIGINT PRIMARY KEY DEFAULT nextval('quarantine_seq'),
    dataset    VARCHAR,
    source     VARCHAR,
    file       VARCHAR,
    row_key    VARCHAR,            -- stable key so re-running an import does not duplicate the row
    raw        VARCHAR,
    reason     VARCHAR,
    created_at TIMESTAMP,
    resolved   BOOLEAN DEFAULT FALSE,
    UNIQUE (dataset, file, row_key, reason)
);

-- A source's yearly figures that contradict the company's own quarters: the rows themselves are in `quarantine`,
-- this says which company and why, so its pages can show the reason beside the dash. Removed when the source is put right.
CREATE TABLE IF NOT EXISTS held_back (
    isin       VARCHAR,
    basis      VARCHAR,            -- C | S
    source     VARCHAR,
    scope      VARCHAR,            -- all (every yearly figure) | sales (only the sales line)
    year_end   DATE,               -- the year that was disproved
    reason     VARCHAR,
    checked_at TIMESTAMP,
    PRIMARY KEY (isin, basis, source)
);

CREATE TABLE IF NOT EXISTS ingest_files (
    source     VARCHAR,
    key        VARCHAR,            -- usually the trading date (YYYY-MM-DD) or a file name
    status     VARCHAR,            -- loaded | missing | error | blocked
    rows       BIGINT,
    sha256     VARCHAR,
    message    VARCHAR,
    fetched_at TIMESTAMP,
    loaded_at  TIMESTAMP,
    PRIMARY KEY (source, key)
);

CREATE SEQUENCE IF NOT EXISTS ingest_run_seq;
CREATE TABLE IF NOT EXISTS ingest_runs (
    id            BIGINT PRIMARY KEY DEFAULT nextval('ingest_run_seq'),
    job           VARCHAR,
    started_at    TIMESTAMP,
    finished_at   TIMESTAMP,
    status        VARCHAR,         -- running | ok | partial | error
    rows_new      BIGINT DEFAULT 0,
    rows_changed  BIGINT DEFAULT 0,
    rows_quarantined BIGINT DEFAULT 0,
    message       VARCHAR
);

-- ---------------------------------------------------------------------------- PEAD (Phase 3)
-- Derived tables, rebuilt from the stored filings and prices by services/pead.py (job `pead_events`).
-- They hold calculations, never source facts, so a rebuild replaces them; every row records the
-- calculation version and time. One event = one company's results for one quarter.
CREATE TABLE IF NOT EXISTS pead_events (
    event_id         VARCHAR PRIMARY KEY,   -- isin:period_end
    isin             VARCHAR,
    symbol           VARCHAR,
    name             VARCHAR,
    period_end       DATE,
    fiscal_label     VARCHAR,               -- e.g. Q2 FY27
    event_time       TIMESTAMP,             -- first public moment (IST wall clock)
    time_source      VARCHAR,               -- announcement | filing_listing
    listing_time     TIMESTAMP,             -- earliest results-filing listing for the quarter
    announcement_time TIMESTAMP,            -- matched "Outcome of Board Meeting" / results announcement
    timing_class     VARCHAR,               -- pre_market | during_market | post_market | weekend_holiday
    day0             DATE,                  -- first session in which the result could be traded
    day0_reason      VARCHAR,
    knowledge_cutoff TIMESTAMP,             -- figures dated after this are not used for the event
    source_url       VARCHAR,
    basis            VARCHAR,               -- C | S: basis of the headline surprise figures
    security_status  VARCHAR,               -- active | inactive (delisted or not traded lately)
    industry         VARCHAR,
    sector_index     VARCHAR,
    -- surprise
    sue              DOUBLE,
    sue_n            INTEGER,
    sue_sigma        DOUBLE,
    sue_flags        VARCHAR,
    sue_reason       VARCHAR,
    eps              DOUBLE,                -- split/bonus adjusted to the Day 0 share base
    eps_year_ago     DOUBLE,
    sue_c            DOUBLE,
    sue_s            DOUBLE,
    rev_yoy          DOUBLE,
    rev_qoq          DOUBLE,
    rev_yoy_accel    DOUBLE,
    rev_qoq_vs_season DOUBLE,
    ebitda_yoy       DOUBLE,
    ebitda_qoq       DOUBLE,
    ebitda_qoq_vs_season DOUBLE,
    pat_yoy          DOUBLE,
    pat_qoq          DOUBLE,
    pat_qoq_vs_season DOUBLE,
    pat_ex_yoy       DOUBLE,                -- PAT growth excluding exceptional items
    exceptional_share_pct DOUBLE,           -- exceptional items as % of PBT this quarter
    margin_yoy_bps   DOUBLE,                -- EBITDA margin change vs a year ago
    margin_qoq_bps   DOUBLE,
    cfo_to_pat       DOUBLE,                -- latest full year filed before the event
    roce             DOUBLE,                -- latest full year filed before the event
    is_lender        BOOLEAN,
    -- price reaction (adjusted prices; NSE)
    prev_close       DOUBLE,                -- Day -1 close, adjusted
    prev_close_raw   DOUBLE,                -- Day -1 close as traded
    day0_open        DOUBLE,
    day0_high        DOUBLE,
    day0_low         DOUBLE,
    day0_close       DOUBLE,
    gap_pct          DOUBLE,
    gap_meaningful   BOOLEAN,               -- false for in-market filings (the open came before the news)
    day0_ret         DOUBLE,
    vol_ratio        DOUBLE,
    deliv_pct        DOUBLE,
    deliv_spike      DOUBLE,                -- Day 0 delivery % minus its 20-session average, points
    close_in_range   DOUBLE,                -- 0 = closed at the low, 1 = at the high
    dist_52w_high    DOUBLE,                -- %, Day -1 close vs the 250-session high
    rs_pre_60        DOUBLE,                -- 60-session return minus Nifty 500's, points
    mcap_cr          DOUBLE,                -- Day -1 market cap, INR crore
    mcap_basis       VARCHAR,               -- exchange | shares_x_price
    adv20_cr         DOUBLE,                -- 20-session average traded value before Day 0, INR crore
    -- event study
    beta             DOUBLE,
    alpha            DOUBLE,
    mm_n             INTEGER,
    ar0              DOUBLE,                -- Day 0 abnormal return vs Nifty 500
    car_d1           DOUBLE,
    car_d2_5         DOUBLE,
    car_d2_20        DOUBLE,
    car_d2_60        DOUBLE,
    car_d2_120       DOUBLE,
    sessions_after   INTEGER,               -- sessions with prices after Day 0 (so far)
    price_breaks     VARCHAR,               -- dates left out: a corporate action broke the adjusted series
    last_traded      DATE,
    status           VARCHAR,               -- ok | no_prices | awaiting_day0 | no_figures
    calc_version     INTEGER,
    computed_at      TIMESTAMP
);

-- The reported comparables behind each event, by basis (S and C kept apart).
CREATE TABLE IF NOT EXISTS pead_event_figures (
    event_id     VARCHAR,
    basis        VARCHAR,
    line_item    VARCHAR,               -- revenue | ebitda | pat | eps_basic | pat_ex_exceptional
    current      DOUBLE,
    year_ago     DOUBLE,
    prev_quarter DOUBLE,
    unit         VARCHAR,
    source       VARCHAR,
    filed_at     TIMESTAMP,
    PRIMARY KEY (event_id, basis, line_item)
);

-- Daily returns around each event, relative day -20 .. +120.
CREATE TABLE IF NOT EXISTS pead_event_returns (
    event_id  VARCHAR,
    rel_day   INTEGER,
    date      DATE,
    ret       DOUBLE,                   -- stock return
    ar_mkt    DOUBLE,                   -- minus Nifty 500
    ar_sector DOUBLE,                   -- minus the sector index
    ar_mm     DOUBLE,                   -- minus the market model (alpha + beta x Nifty 500)
    PRIMARY KEY (event_id, rel_day)
);

CREATE TABLE IF NOT EXISTS pead_meta (
    key   VARCHAR PRIMARY KEY,
    value VARCHAR
);

-- ---------------------------------------------------------------------------- Market Pulse (Phase 4)
-- Source facts from NSE's market reports. Every row carries its source and retrieval time; a changed
-- stored value is written to market_revisions first (provisional figures are sometimes revised).

-- Participant-wise open interest in equity derivatives (number of contracts), one row per participant.
CREATE TABLE IF NOT EXISTS participant_oi (
    date               DATE,
    participant        VARCHAR,          -- Client | DII | FII | Pro | TOTAL (as published)
    fut_idx_long       BIGINT,
    fut_idx_short      BIGINT,
    fut_stk_long       BIGINT,
    fut_stk_short      BIGINT,
    opt_idx_call_long  BIGINT,
    opt_idx_put_long   BIGINT,
    opt_idx_call_short BIGINT,
    opt_idx_put_short  BIGINT,
    opt_stk_call_long  BIGINT,
    opt_stk_put_long   BIGINT,
    opt_stk_call_short BIGINT,
    opt_stk_put_short  BIGINT,
    total_long         BIGINT,
    total_short        BIGINT,
    unit               VARCHAR DEFAULT 'contracts',
    source             VARCHAR,
    retrieved_at       TIMESTAMP,
    status             VARCHAR DEFAULT 'reported',
    PRIMARY KEY (date, participant)
);

-- Open interest of index derivatives per underlying, summed from the F&O bhavcopy (the file itself is not kept).
CREATE TABLE IF NOT EXISTS option_oi_daily (
    date          DATE,
    underlying    VARCHAR,               -- NIFTY | BANKNIFTY | FINNIFTY | MIDCPNIFTY | NIFTYNXT50 ...
    call_oi       DOUBLE,                -- all expiries
    put_oi        DOUBLE,
    near_expiry   DATE,
    near_call_oi  DOUBLE,
    near_put_oi   DOUBLE,
    fut_oi        DOUBLE,
    unit          VARCHAR,               -- as published by the file (open interest quantity)
    source        VARCHAR,
    retrieved_at  TIMESTAMP,
    status        VARCHAR DEFAULT 'reported',
    PRIMARY KEY (date, underlying)
);

-- FII/FPI and DII buying and selling in the cash market (Rs crore), NSE's provisional daily report.
CREATE TABLE IF NOT EXISTS fii_dii_cash (
    date         DATE,
    category     VARCHAR,                -- FII | DII
    scope        VARCHAR,                -- all_exchanges (NSE + BSE + MSEI) | nse
    buy_value    DECIMAL(18, 2),
    sell_value   DECIMAL(18, 2),
    net_value    DECIMAL(18, 2),
    unit         VARCHAR DEFAULT 'INR_CR',
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    status       VARCHAR DEFAULT 'provisional',
    PRIMARY KEY (date, category, scope)
);

-- Surveillance lists (ASM long and short term, GSM). One row per stay on a list: first_seen .. last_seen.
CREATE TABLE IF NOT EXISTS surveillance (
    list         VARCHAR,                -- ASM-LT | ASM-ST | GSM
    symbol       VARCHAR,
    isin         VARCHAR,
    company      VARCHAR,
    stage        VARCHAR,
    code         VARCHAR,
    description  VARCHAR,
    first_seen   DATE,
    last_seen    DATE,
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    PRIMARY KEY (list, symbol, first_seen)
);

CREATE TABLE IF NOT EXISTS surveillance_meta (
    list         VARCHAR PRIMARY KEY,
    as_of        DATE,
    members      INTEGER,
    retrieved_at TIMESTAMP
);

-- Bulk, block and short-selling deals as published (client names as disclosed by the exchange).
CREATE TABLE IF NOT EXISTS deals (
    id           VARCHAR PRIMARY KEY,    -- hash of the published row
    date         DATE,
    kind         VARCHAR,                -- bulk | block | short
    symbol       VARCHAR,
    isin         VARCHAR,
    security     VARCHAR,
    client       VARCHAR,
    side         VARCHAR,                -- BUY | SELL | NULL (short deals)
    quantity     BIGINT,
    price        DOUBLE,                 -- weighted average trade price
    remarks      VARCHAR,
    source       VARCHAR,
    retrieved_at TIMESTAMP
);

-- Insider trading (SEBI PIT) disclosures, fetched per company.
CREATE TABLE IF NOT EXISTS insider_trades (
    id            VARCHAR PRIMARY KEY,   -- nse:pid:did
    isin          VARCHAR,
    symbol        VARCHAR,
    company       VARCHAR,
    person        VARCHAR,
    category      VARCHAR,               -- Promoter | Director | KMP | Immediate relative | Other ...
    security_type VARCHAR,
    trade_type    VARCHAR,               -- Buy | Sell | Pledge | Revoke | ... as disclosed
    mode          VARCHAR,
    quantity      DOUBLE,
    value         DOUBLE,                -- rupees
    before_pct    DOUBLE,
    after_pct     DOUBLE,
    from_date     DATE,
    to_date       DATE,
    intimated_on  DATE,
    broadcast_at  TIMESTAMP,             -- IST wall clock
    link          VARCHAR,
    source        VARCHAR,
    retrieved_at  TIMESTAMP
);

-- Takeover-code (SAST Regulation 29) disclosures, market-wide.
CREATE TABLE IF NOT EXISTS sast_disclosures (
    id           VARCHAR PRIMARY KEY,    -- nse:application number
    isin         VARCHAR,
    symbol       VARCHAR,
    company      VARCHAR,
    acquirer     VARCHAR,
    regulation   VARCHAR,
    deal_type    VARCHAR,                -- Acquisition | Sale
    promoter     BOOLEAN,
    shares_after DOUBLE,
    pct_after    DOUBLE,
    period       VARCHAR,                -- as disclosed
    broadcast_at TIMESTAMP,
    link         VARCHAR,
    source       VARCHAR,
    retrieved_at TIMESTAMP
);

CREATE TABLE IF NOT EXISTS ipo_issues (
    symbol           VARCHAR,
    company          VARCHAR,
    stage            VARCHAR,            -- open | upcoming | closed
    segment          VARCHAR,            -- Mainboard | SME
    issue_type       VARCHAR,
    price_band       VARCHAR,            -- as published, e.g. "Rs.112 to Rs.118"
    issue_size       DOUBLE,             -- shares offered
    open_date        DATE,
    close_date       DATE,
    listing_date     DATE,
    subscribed_times DOUBLE,             -- bids / shares offered, while open
    security_type    VARCHAR,
    source           VARCHAR,
    retrieved_at     TIMESTAMP,
    PRIMARY KEY (symbol, open_date)
);

CREATE TABLE IF NOT EXISTS market_holidays (
    segment      VARCHAR,                -- CM (equities) | FO ...
    date         DATE,
    description  VARCHAR,
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    PRIMARY KEY (segment, date)
);

-- Corporate actions announced ahead (forward calendar). Kept apart from corporate_actions, which drives price adjustment.
CREATE TABLE IF NOT EXISTS upcoming_actions (
    symbol       VARCHAR,
    isin         VARCHAR,
    company      VARCHAR,
    subject      VARCHAR,
    ex_date      DATE,
    record_date  DATE,
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    PRIMARY KEY (symbol, ex_date, subject)
);

CREATE SEQUENCE IF NOT EXISTS market_revision_seq;
CREATE TABLE IF NOT EXISTS market_revisions (
    id         BIGINT PRIMARY KEY DEFAULT nextval('market_revision_seq'),
    dataset    VARCHAR,
    row_key    VARCHAR,
    field      VARCHAR,
    old_value  VARCHAR,
    new_value  VARCHAR,
    source     VARCHAR,
    revised_at TIMESTAMP
);

-- Derived Market Pulse tables, rebuilt by services/pulse.py (job `market_pulse`). Calculations, not source facts.
CREATE TABLE IF NOT EXISTS mood_readings (
    date     DATE,
    reading  VARCHAR,
    raw      DOUBLE,
    score    DOUBLE,                     -- 0-100 percentile rank over the reading's last 250 sessions (NULL until it has them)
    window_n INTEGER,
    PRIMARY KEY (date, reading)
);

CREATE TABLE IF NOT EXISTS mood_daily (
    date     DATE PRIMARY KEY,
    score    DOUBLE,
    zone     VARCHAR,
    readings INTEGER,
    missing  VARCHAR                     -- comma-separated reading keys left out that day
);

CREATE TABLE IF NOT EXISTS pulse_meta (
    key   VARCHAR PRIMARY KEY,
    value VARCHAR
);

-- Macro, commodity and production trackers. Series from the market tables are read on the fly;
-- imported and official-statistics series keep their points here.
CREATE TABLE IF NOT EXISTS tracker_series (
    id          VARCHAR PRIMARY KEY,
    name        VARCHAR,
    category    VARCHAR,                 -- macro | commodity | production
    unit        VARCHAR,
    frequency   VARCHAR,                 -- daily | monthly | quarterly | irregular
    origin      VARCHAR,                 -- market | official | imported
    source      VARCHAR,
    status      VARCHAR,                 -- reported | imported
    description VARCHAR,
    links       VARCHAR,                 -- JSON {"industries": [...], "symbols": [...]}
    created_at  TIMESTAMP,
    updated_at  TIMESTAMP
);

CREATE TABLE IF NOT EXISTS tracker_points (
    series_id    VARCHAR,
    date         DATE,                   -- the period's end date (a month's last day for monthly data)
    value        DOUBLE,
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    status       VARCHAR,
    PRIMARY KEY (series_id, date)
);

-- Mutual-fund NAVs from AMFI (Phase 5), only for funds held in a portfolio. A changed NAV for a stored
-- day is written to market_revisions first.
CREATE TABLE IF NOT EXISTS mf_nav (
    isin         VARCHAR,
    date         DATE,
    scheme_code  VARCHAR,
    scheme_name  VARCHAR,
    nav          DECIMAL(18, 6),
    category     VARCHAR,                -- AMFI's scheme category, e.g. "Equity Scheme - ELSS"
    source       VARCHAR,
    retrieved_at TIMESTAMP,
    status       VARCHAR DEFAULT 'reported',
    PRIMARY KEY (isin, date)
);

-- Document library (Phase 6): my annual reports, presentations and concall transcripts. The PDFs stay in
-- documents/library/; their text is extracted on this Mac. `filed_by` says whether the company, type and
-- period were recognised automatically ('auto', with the evidence) or set by me ('user').
CREATE TABLE IF NOT EXISTS documents (
    id              VARCHAR PRIMARY KEY,   -- first 16 hex characters of the file's SHA-256
    sha256          VARCHAR,
    filename        VARCHAR,               -- the name the file arrived with
    stored_name     VARCHAR,               -- the file under documents/library/
    bytes           BIGINT,
    isin            VARCHAR,
    doc_type        VARCHAR,               -- concall_transcript | annual_report | presentation | results | other
    period_end      DATE,                  -- the quarter or year the document is about
    period_type     VARCHAR,               -- Q | A
    title           VARCHAR,
    pages           INTEGER,
    text_pages      INTEGER,               -- pages that have selectable text
    chars           BIGINT,
    status          VARCHAR,               -- ready | no_text | error
    note            VARCHAR,
    filed_by        VARCHAR,               -- auto | user
    filing_evidence VARCHAR,               -- JSON: what the automatic filing matched
    source          VARCHAR,               -- upload | nse_announcement | nse_annual_report
    source_url      VARCHAR,
    published_at    TIMESTAMP,             -- exchange broadcast time (IST wall clock) when it came from the exchange
    added_at        TIMESTAMP              -- UTC
);

CREATE TABLE IF NOT EXISTS document_pages (
    doc_id VARCHAR,
    page   INTEGER,                        -- 1-based, as a PDF reader shows it
    text   VARCHAR,
    PRIMARY KEY (doc_id, page)
);

-- Search units: a page cut into passages. The full-text index (DuckDB FTS) is built over `text`.
CREATE TABLE IF NOT EXISTS document_chunks (
    chunk_id VARCHAR PRIMARY KEY,          -- doc_id:page:seq
    doc_id   VARCHAR,
    page     INTEGER,
    seq      INTEGER,
    text     VARCHAR,
    speaker  VARCHAR,                      -- transcripts: who is speaking when the passage starts
    role     VARCHAR                       -- management | analyst | moderator
);

-- AI output about a document (concall summary). Derived: it can be rebuilt; every item in the payload
-- carries the page and the quoted words it rests on.
CREATE TABLE IF NOT EXISTS document_summaries (
    doc_id     VARCHAR,
    kind       VARCHAR,                    -- concall
    created_at TIMESTAMP,
    engine     VARCHAR,                    -- ollama | anthropic
    model      VARCHAR,
    payload    VARCHAR,                    -- JSON
    PRIMARY KEY (doc_id, kind)
);

CREATE TABLE IF NOT EXISTS document_meta (
    key   VARCHAR PRIMARY KEY,
    value VARCHAR
);

-- Demonstration data lives in its own schema and is never joined with the tables above.
CREATE SCHEMA IF NOT EXISTS demo;
