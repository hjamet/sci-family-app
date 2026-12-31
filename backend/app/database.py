import os
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker, declarative_base
from sqlalchemy.pool import NullPool

# Determine database URL:
# 1. DATABASE_URL or POSTGRES_URL from environment (e.g. Supabase Postgres Pooler port 6543)
# 2. Fallback to local SQLite database (sci_family.db)
raw_db_url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL")

if raw_db_url:
    # Normalize postgres:// to postgresql://
    if raw_db_url.startswith("postgres://"):
        raw_db_url = raw_db_url.replace("postgres://", "postgresql://", 1)
    
    # If using postgresql:// without explicit driver, check if pg8000 should be used
    if raw_db_url.startswith("postgresql://") and not raw_db_url.startswith("postgresql+"):
        try:
            import psycopg2
            SQLALCHEMY_DATABASE_URL = raw_db_url
        except ImportError:
            # Fall back to pure-Python pg8000 driver (reliable on Vercel / serverless)
            SQLALCHEMY_DATABASE_URL = raw_db_url.replace("postgresql://", "postgresql+pg8000://", 1)
    else:
        SQLALCHEMY_DATABASE_URL = raw_db_url
else:
    default_db = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "sci_family.db")
    db_path = os.getenv("DATABASE_PATH", default_db)
    SQLALCHEMY_DATABASE_URL = f"sqlite:///{db_path}"

# Detect if dialect is SQLite
is_sqlite = SQLALCHEMY_DATABASE_URL.startswith("sqlite")

if is_sqlite:
    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        connect_args={"check_same_thread": False}
    )

    # Enable WAL mode and foreign keys for SQLite only
    @event.listens_for(engine, "connect")
    def set_sqlite_pragma(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL;")
        cursor.execute("PRAGMA foreign_keys=ON;")
        cursor.close()
else:
    # PostgreSQL configuration (Supabase Pooler port 6543 / Supavisor / Serverless)
    # Un pool léger avec pool_pre_ping et pool_recycle réutilise la connexion TCP/SSL
    # pendant la durée de vie du warm container (économisant 600ms à 1000ms par requête),
    # tout en évitant les connexions périmées ou coupées par Supavisor.
    if "pg8000" in SQLALCHEMY_DATABASE_URL:
        pg_connect_args = {"tcp_keepalive": True, "timeout": 10}
    else:
        pg_connect_args = {
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 5,
            "connect_timeout": 10,
        }

    engine_kwargs = {
        "connect_args": pg_connect_args,
    }

    if os.getenv("VERCEL"):
        engine_kwargs["poolclass"] = NullPool
    else:
        engine_kwargs.update({
            "pool_size": 5,
            "max_overflow": 10,
            "pool_recycle": 300,
            "pool_pre_ping": True,
        })

    engine = create_engine(
        SQLALCHEMY_DATABASE_URL,
        **engine_kwargs
    )

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def init_db(target_engine=None, force_init: bool = False):
    """
    Migration automatique et sécurisée du schéma de base de données.
    Vérifie et applique les migrations structurelles indispensables (ex: charge_points sur tasks).
    Garantit l'absence d'erreur 500 sur les endpoints /api/tasks et /api/workload/summary.
    """
    if os.getenv("VERCEL") and not force_init:
        return
    eng = target_engine or engine
    from sqlalchemy import text
    try:
        with eng.connect() as conn:
            if eng.dialect.name == "sqlite":
                check_table = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='tasks'")).fetchone()
                if check_table:
                    cursor = conn.execute(text("PRAGMA table_info(tasks)"))
                    existing_cols = {row[1] for row in cursor.fetchall()}
                    if "charge_points" not in existing_cols:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN charge_points INTEGER DEFAULT 3;"))
                        conn.execute(text("UPDATE tasks SET charge_points = 3 WHERE charge_points IS NULL;"))
                        conn.commit()
                    if "key_values" not in existing_cols:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN key_values TEXT;"))
                        conn.commit()
                    if "custom_fields" not in existing_cols:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN custom_fields TEXT DEFAULT '[]';"))
                        conn.commit()
                    if "onsite_presence" not in existing_cols:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN onsite_presence BOOLEAN DEFAULT 1 NOT NULL;"))
                        conn.commit()
                    if "assigned_reservation_id" not in existing_cols:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN assigned_reservation_id INTEGER REFERENCES reservations(id) ON DELETE SET NULL;"))
                        conn.commit()
                    if "taken_over_from_id" not in existing_cols:
                        conn.execute(text("ALTER TABLE tasks ADD COLUMN taken_over_from_id INTEGER REFERENCES members(id) ON DELETE SET NULL;"))
                        conn.commit()
                    # Normalisation douce des libellés d'urgence legacy (Critique/Haute/Planifié) sans toucher aux titulaires (Option 1)
                    conn.execute(text("UPDATE tasks SET onsite_presence = 1 WHERE onsite_presence IS NULL;"))
                    conn.execute(text("UPDATE tasks SET priority = 'Immédiate' WHERE LOWER(priority) IN ('critique', 'urgent', 'urgente');"))
                    conn.execute(text("UPDATE tasks SET priority = 'Rapide' WHERE LOWER(priority) IN ('haute', 'high');"))
                    conn.execute(text("UPDATE tasks SET priority = 'Sans urgence' WHERE LOWER(priority) IN ('planifié', 'planifie', 'basse');"))
                    conn.commit()

                check_projects = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='projects'")).fetchone()
                if check_projects:
                    cursor_p = conn.execute(text("PRAGMA table_info(projects)"))
                    existing_proj_cols = {row[1] for row in cursor_p.fetchall()}
                    if "key_values" not in existing_proj_cols:
                        conn.execute(text("ALTER TABLE projects ADD COLUMN key_values TEXT;"))
                        conn.commit()
                    if "custom_fields" not in existing_proj_cols:
                        conn.execute(text("ALTER TABLE projects ADD COLUMN custom_fields TEXT DEFAULT '[]';"))
                        conn.commit()
                # Migrations Trésorerie & Dépenses (SQLite)
                check_ledger = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='member_ledger_entries'")).fetchone()
                if not check_ledger:
                    conn.execute(text("""
                        CREATE TABLE IF NOT EXISTS member_ledger_entries (
                            id INTEGER PRIMARY KEY AUTOINCREMENT,
                            member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                            entry_type VARCHAR(50) NOT NULL,
                            amount FLOAT NOT NULL,
                            balance_after FLOAT,
                            entry_date DATETIME NOT NULL,
                            description VARCHAR(255),
                            expense_id INTEGER REFERENCES member_expenses(id) ON DELETE SET NULL,
                            bank_transaction_id INTEGER REFERENCES bank_transactions(id) ON DELETE SET NULL,
                            call_for_funds_id INTEGER REFERENCES calls_for_funds(id) ON DELETE SET NULL,
                            created_at DATETIME,
                            updated_at DATETIME
                        );
                    """))
                    conn.commit()

                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_member_ledger_entries_bank_tx ON member_ledger_entries (bank_transaction_id) WHERE bank_transaction_id IS NOT NULL;"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_member_ledger_entries_expense_id ON member_ledger_entries (expense_id) WHERE expense_id IS NOT NULL;"))
                conn.commit()

                check_expenses = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='member_expenses'")).fetchone()
                if check_expenses:
                    cursor_exp = conn.execute(text("PRAGMA table_info(member_expenses)"))
                    existing_exp_cols = {row[1] for row in cursor_exp.fetchall()}
                    if "task_id" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE member_expenses ADD COLUMN task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL;"))
                        conn.commit()
                    if "rejection_reason" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE member_expenses ADD COLUMN rejection_reason TEXT;"))
                        conn.commit()

                check_members = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='members'")).fetchone()
                if check_members:
                    cursor_mem = conn.execute(text("PRAGMA table_info(members)"))
                    existing_mem_cols = {row[1] for row in cursor_mem.fetchall()}
                    if "payment_reference" not in existing_mem_cols:
                        conn.execute(text("ALTER TABLE members ADD COLUMN payment_reference VARCHAR(50);"))
                        conn.commit()

                check_calls = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='calls_for_funds'")).fetchone()
                if check_calls:
                    cursor_calls = conn.execute(text("PRAGMA table_info(calls_for_funds)"))
                    existing_calls_cols = {row[1] for row in cursor_calls.fetchall()}
                    if "balance_before" not in existing_calls_cols:
                        conn.execute(text("ALTER TABLE calls_for_funds ADD COLUMN balance_before FLOAT DEFAULT 0.0;"))
                        conn.commit()
                    if "amount_due" not in existing_calls_cols:
                        conn.execute(text("ALTER TABLE calls_for_funds ADD COLUMN amount_due FLOAT DEFAULT 50.0;"))
                        conn.commit()
                    if "bank_transaction_id" not in existing_calls_cols:
                        conn.execute(text("ALTER TABLE calls_for_funds ADD COLUMN bank_transaction_id INTEGER;"))
                        conn.commit()
                    if "paid_at" not in existing_calls_cols:
                        conn.execute(text("ALTER TABLE calls_for_funds ADD COLUMN paid_at DATETIME;"))
                        conn.commit()
            else:
                # PostgreSQL (Supabase)
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS charge_points INTEGER DEFAULT 3;"))
                conn.execute(text("UPDATE tasks SET charge_points = 3 WHERE charge_points IS NULL;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS key_values TEXT;"))
                conn.execute(text("ALTER TABLE projects ADD COLUMN IF NOT EXISTS key_values TEXT;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS custom_fields TEXT DEFAULT '[]';"))
                conn.execute(text("ALTER TABLE projects ADD COLUMN IF NOT EXISTS custom_fields TEXT DEFAULT '[]';"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS onsite_presence BOOLEAN DEFAULT TRUE NOT NULL;"))
                conn.execute(text("UPDATE tasks SET onsite_presence = TRUE WHERE onsite_presence IS NULL;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS assigned_reservation_id INTEGER REFERENCES reservations(id) ON DELETE SET NULL;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS taken_over_from_id INTEGER REFERENCES members(id) ON DELETE SET NULL;"))
                # Normalisation douce des libellés d'urgence legacy (Critique/Haute/Planifié) sans toucher aux titulaires (Option 1)
                conn.execute(text("UPDATE tasks SET priority = 'Immédiate' WHERE LOWER(priority) IN ('critique', 'urgent', 'urgente');"))
                conn.execute(text("UPDATE tasks SET priority = 'Rapide' WHERE LOWER(priority) IN ('haute', 'high');"))
                conn.execute(text("UPDATE tasks SET priority = 'Sans urgence' WHERE LOWER(priority) IN ('planifié', 'planifie', 'basse');"))

                # Migrations Trésorerie & Dépenses (PostgreSQL Supabase)
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS member_ledger_entries (
                        id SERIAL PRIMARY KEY,
                        member_id INTEGER NOT NULL REFERENCES members(id) ON DELETE CASCADE,
                        entry_type VARCHAR(50) NOT NULL,
                        amount FLOAT NOT NULL,
                        balance_after FLOAT,
                        entry_date TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
                        description VARCHAR(255),
                        expense_id INTEGER REFERENCES member_expenses(id) ON DELETE SET NULL,
                        bank_transaction_id INTEGER REFERENCES bank_transactions(id) ON DELETE SET NULL,
                        call_for_funds_id INTEGER REFERENCES calls_for_funds(id) ON DELETE SET NULL,
                        created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                        updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                    );
                """))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_member_ledger_entries_member_id ON member_ledger_entries (member_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_member_ledger_entries_bank_tx ON member_ledger_entries (bank_transaction_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_member_ledger_entries_call ON member_ledger_entries (call_for_funds_id);"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_member_ledger_entries_bank_tx ON member_ledger_entries (bank_transaction_id) WHERE bank_transaction_id IS NOT NULL;"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_member_ledger_entries_expense_id ON member_ledger_entries (expense_id) WHERE expense_id IS NOT NULL;"))

                conn.execute(text("ALTER TABLE member_expenses ADD COLUMN IF NOT EXISTS task_id INTEGER REFERENCES tasks(id) ON DELETE SET NULL;"))
                conn.execute(text("ALTER TABLE member_expenses ADD COLUMN IF NOT EXISTS rejection_reason TEXT;"))
                conn.execute(text("ALTER TABLE member_expenses ADD COLUMN IF NOT EXISTS payer_type VARCHAR(50) DEFAULT 'member';"))
                conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS payment_reference VARCHAR(50);"))
                conn.execute(text("ALTER TABLE calls_for_funds ADD COLUMN IF NOT EXISTS balance_before FLOAT DEFAULT 0.0;"))
                conn.execute(text("ALTER TABLE calls_for_funds ADD COLUMN IF NOT EXISTS amount_due FLOAT DEFAULT 50.0;"))
                conn.execute(text("ALTER TABLE calls_for_funds ADD COLUMN IF NOT EXISTS bank_transaction_id INTEGER REFERENCES bank_transactions(id) ON DELETE SET NULL;"))
                conn.execute(text("ALTER TABLE calls_for_funds ADD COLUMN IF NOT EXISTS paid_at TIMESTAMP;"))

                conn.commit()

            # Normalisation et synchronisation des payment_reference pour chaque membre
            try:
                import unicodedata
                mem_rows = conn.execute(text("SELECT id, prenom, name, payment_reference FROM members")).fetchall()
                for r in mem_rows:
                    m_id, m_prenom, m_name, m_pref = r[0], r[1], r[2], r[3]
                    if not m_pref or not m_pref.strip():
                        raw_tag = m_prenom or m_name or f"MEMBRE{m_id}"
                        # Dé-accentuer et nettoyer
                        clean_tag = unicodedata.normalize('NFKD', raw_tag).encode('ASCII', 'ignore').decode('utf-8')
                        clean_tag = "".join(c for c in clean_tag if c.isalnum()).upper()
                        pref = f"HLV-{clean_tag}"
                        conn.execute(
                            text("UPDATE members SET payment_reference = :pref WHERE id = :id"),
                            {"pref": pref, "id": m_id}
                        )
                conn.commit()
            except Exception as sync_pref_err:
                pass

    except Exception as exc:
        import logging
        logging.getLogger("sci_api").warning(f"Notice auto-migration database.py (charge_points): {exc}")

    try:
        from .onboarding_service import run_onboarding_migrations
        run_onboarding_migrations(eng)
    except Exception as exc:
        import logging
        logging.getLogger("sci_api").warning(f"Notice auto-migration database.py (onboarding): {exc}")

    try:
        from .migrate_notifications import migrate_engine
        migrate_engine(eng)
    except Exception as exc:
        import logging
        logging.getLogger("sci_api").warning(f"Notice auto-migration database.py (notifications/members): {exc}")

    try:
        with eng.connect() as conn:
            conn.execute(text("""
                UPDATE tasks
                SET status = 'TODO'
                WHERE (
                    id IN (SELECT task_id FROM member_expenses WHERE task_id IS NOT NULL)
                    OR key_values LIKE '%"expense_id"%'
                )
                  AND status = 'PROPOSED';
            """))
            conn.commit()
    except Exception as mig_tasks_err:
        pass

    try:
        ensure_tasks_shop_schema_once(eng)
    except Exception as shop_mig_err:
        import logging
        logging.getLogger("sci_api").warning(f"Notice auto-migration database.py (tasks_shop): {shop_mig_err}")

    try:
        ensure_email_preview_schema_once(eng)
    except Exception as preview_mig_err:
        import logging
        logging.getLogger("sci_api").warning(f"Notice auto-migration database.py (email_preview): {preview_mig_err}")

    try:
        ensure_tricount_schema_once(eng)
    except Exception as tricount_mig_err:
        import logging
        logging.getLogger("sci_api").warning(f"Notice auto-migration database.py (tricount): {tricount_mig_err}")

_TASKS_PRESENCE_SCHEMA_READY = False


def ensure_tasks_presence_schema_once(target_engine=None) -> bool:
    """
    Vérification lecture seule (zéro verrou DDL dès que les colonnes existent) des 3 colonnes
    de présence/reprise sur `tasks` (onsite_presence, assigned_reservation_id, taken_over_from_id)
    + normalisation douce des libellés d'urgence (Option 1 : titulaires existants préservés).
    Exécute ALTER TABLE uniquement lors du tout premier démarrage où une colonne manque réellement.
    """
    global _TASKS_PRESENCE_SCHEMA_READY
    if _TASKS_PRESENCE_SCHEMA_READY:
        return True

    eng = target_engine or engine
    from sqlalchemy import text
    required = {"onsite_presence", "assigned_reservation_id", "taken_over_from_id"}
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            check_table = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='tasks'")).fetchone()
            if not check_table:
                return False
            existing_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(tasks)")).fetchall()}
            missing = required - existing_cols
            if missing:
                if "onsite_presence" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN onsite_presence BOOLEAN DEFAULT 1 NOT NULL;"))
                if "assigned_reservation_id" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN assigned_reservation_id INTEGER REFERENCES reservations(id) ON DELETE SET NULL;"))
                if "taken_over_from_id" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN taken_over_from_id INTEGER REFERENCES members(id) ON DELETE SET NULL;"))
                conn.execute(text("UPDATE tasks SET onsite_presence = 1 WHERE onsite_presence IS NULL;"))
                conn.execute(text("UPDATE tasks SET priority = 'Immédiate' WHERE LOWER(priority) IN ('critique', 'urgent', 'urgente');"))
                conn.execute(text("UPDATE tasks SET priority = 'Rapide' WHERE LOWER(priority) IN ('haute', 'high');"))
                conn.execute(text("UPDATE tasks SET priority = 'Sans urgence' WHERE LOWER(priority) IN ('planifié', 'planifie', 'basse');"))
                conn.commit()
        else:
            rows = conn.execute(text("""
                SELECT column_name
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND table_name = 'tasks'
                  AND column_name IN ('onsite_presence', 'assigned_reservation_id', 'taken_over_from_id')
            """)).fetchall()
            existing_cols = {r[0] for r in rows}
            missing = required - existing_cols
            if missing:
                conn.execute(text("SET LOCAL lock_timeout = '5s';"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS onsite_presence BOOLEAN DEFAULT TRUE NOT NULL;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS assigned_reservation_id INTEGER REFERENCES reservations(id) ON DELETE SET NULL;"))
                conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS taken_over_from_id INTEGER REFERENCES members(id) ON DELETE SET NULL;"))
                conn.execute(text("UPDATE tasks SET onsite_presence = TRUE WHERE onsite_presence IS NULL;"))
                conn.execute(text("UPDATE tasks SET priority = 'Immédiate' WHERE LOWER(priority) IN ('critique', 'urgent', 'urgente');"))
                conn.execute(text("UPDATE tasks SET priority = 'Rapide' WHERE LOWER(priority) IN ('haute', 'high');"))
                conn.execute(text("UPDATE tasks SET priority = 'Sans urgence' WHERE LOWER(priority) IN ('planifié', 'planifie', 'basse');"))
                conn.commit()

    _TASKS_PRESENCE_SCHEMA_READY = True
    return True


_TASKS_SHOP_SCHEMA_READY = False


def ensure_tasks_shop_schema_once(target_engine=None) -> bool:
    """
    Vérification lecture seule (zéro verrou DDL dès que les colonnes existent) des colonnes
    du Magasin de tâches unifié, de la co-validation, des labels, du classement par membre
    et des notifications intelligentes (rappel séjour 24 h + relance dernier au classement) :
    - tasks : published_at, locked_points, is_collective, collective_completions, labels, contributors
    - members : include_in_leaderboard (5 enfants=True ; parents Élisabeth & Frédéric=False par défaut), last_rank_reminder_at, was_last_in_leaderboard
    - reservations : stay_reminder_24h_sent_at
    """
    global _TASKS_SHOP_SCHEMA_READY
    if _TASKS_SHOP_SCHEMA_READY:
        return True

    eng = target_engine or engine
    from sqlalchemy import text
    required_task_cols = {
        "published_at",
        "locked_points",
        "is_collective",
        "collective_completions",
        "labels",
        "contributors",
        "urgency_score",
        "needs_review",
        "reviewed_by",
        "reviewed_at",
    }
    required_member_cols = {"include_in_leaderboard", "last_rank_reminder_at", "was_last_in_leaderboard"}
    required_res_cols = {"stay_reminder_24h_sent_at"}
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            check_table = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='tasks'")).fetchone()
            if not check_table:
                return False
            existing_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(tasks)")).fetchall()}
            missing = required_task_cols - existing_cols
            if missing:
                if "published_at" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN published_at DATETIME;"))
                if "locked_points" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN locked_points FLOAT;"))
                if "is_collective" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN is_collective BOOLEAN DEFAULT 0 NOT NULL;"))
                if "collective_completions" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN collective_completions TEXT;"))
                if "labels" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN labels TEXT;"))
                if "contributors" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN contributors TEXT;"))
                if "urgency_score" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN urgency_score INTEGER DEFAULT 5;"))
                    conn.execute(text("""
                        UPDATE tasks
                        SET urgency_score = CASE
                            WHEN LOWER(COALESCE(priority, '')) IN ('immédiate', 'immediate', 'critique', 'urgent', 'urgente') THEN 9
                            WHEN LOWER(COALESCE(priority, '')) IN ('rapide', 'haute', 'high', 'élevée', 'elevee') THEN 7
                            WHEN LOWER(COALESCE(priority, '')) IN ('sans urgence', 'planifié', 'planifie', 'basse', 'low', 'faible') THEN 2
                            ELSE 5
                        END;
                    """))
                if "needs_review" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN needs_review BOOLEAN DEFAULT 0 NOT NULL;"))
                if "reviewed_by" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN reviewed_by VARCHAR(100);"))
                if "reviewed_at" in missing:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN reviewed_at DATETIME;"))
                conn.execute(text("""
                    UPDATE tasks
                    SET published_at = created_at
                    WHERE published_at IS NULL
                      AND UPPER(COALESCE(status, '')) IN ('EN_COURS', 'A_FAIRE', 'TODO');
                """))
                conn.commit()

            check_members = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='members'")).fetchone()
            if check_members:
                existing_m_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(members)")).fetchall()}
                missing_m = required_member_cols - existing_m_cols
                if missing_m:
                    if "include_in_leaderboard" in missing_m:
                        conn.execute(text("ALTER TABLE members ADD COLUMN include_in_leaderboard BOOLEAN DEFAULT 1 NOT NULL;"))
                        conn.execute(text("""
                            UPDATE members
                            SET include_in_leaderboard = 0, was_last_in_leaderboard = 0
                            WHERE LOWER(COALESCE(prenom, '')) LIKE 'fr%d%ric%'
                               OR LOWER(COALESCE(name, '')) LIKE '%fr%d%ric%'
                               OR LOWER(COALESCE(prenom, '')) IN ('maman', 'elisabeth', 'élisabeth', 'elizabeth')
                               OR LOWER(COALESCE(name, '')) LIKE '%lisabeth%'
                               OR LOWER(COALESCE(name, '')) LIKE '%lizabeth%'
                               OR LOWER(COALESCE(email, '')) IN ('frdjamet@gmail.com', 'elizabeth_jamet@yahoo.fr', 'elisabeth.jamet@yahoo.fr')
                               OR COALESCE(monthly_contribution, 0) >= 500;
                        """))
                    if "last_rank_reminder_at" in missing_m:
                        conn.execute(text("ALTER TABLE members ADD COLUMN last_rank_reminder_at DATETIME;"))
                    if "was_last_in_leaderboard" in missing_m:
                        conn.execute(text("ALTER TABLE members ADD COLUMN was_last_in_leaderboard BOOLEAN DEFAULT 0 NOT NULL;"))
                    conn.commit()

            check_res = conn.execute(text("SELECT name FROM sqlite_master WHERE type='table' AND name='reservations'")).fetchone()
            if check_res:
                existing_r_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(reservations)")).fetchall()}
                if "stay_reminder_24h_sent_at" not in existing_r_cols:
                    conn.execute(text("ALTER TABLE reservations ADD COLUMN stay_reminder_24h_sent_at DATETIME;"))
                    conn.commit()
        else:
            rows = conn.execute(text("""
                SELECT table_name, column_name, data_type
                FROM information_schema.columns
                WHERE table_schema = current_schema()
                  AND (
                    (table_name = 'tasks' AND column_name IN ('published_at', 'locked_points', 'is_collective', 'collective_completions', 'labels', 'contributors', 'urgency_score', 'needs_review', 'reviewed_by', 'reviewed_at'))
                    OR (table_name = 'members' AND column_name IN ('include_in_leaderboard', 'last_rank_reminder_at', 'was_last_in_leaderboard'))
                    OR (table_name = 'reservations' AND column_name IN ('stay_reminder_24h_sent_at'))
                  )
            """)).fetchall()
            existing_t_cols = {r[1] for r in rows if r[0] == "tasks"}
            existing_m_cols = {r[1] for r in rows if r[0] == "members"}
            existing_r_cols = {r[1] for r in rows if r[0] == "reservations"}
            locked_pts_dtype = next((str(r[2]).lower() for r in rows if r[0] == "tasks" and r[1] == "locked_points"), None)
            needs_locked_pts_float_upgrade = locked_pts_dtype in ("integer", "smallint", "bigint")
            missing_t = required_task_cols - existing_t_cols
            missing_m = required_member_cols - existing_m_cols
            missing_r = required_res_cols - existing_r_cols
            if missing_t or missing_m or missing_r or needs_locked_pts_float_upgrade:
                conn.execute(text("SET LOCAL lock_timeout = '5s';"))
                if needs_locked_pts_float_upgrade:
                    conn.execute(text("ALTER TABLE tasks ALTER COLUMN locked_points TYPE DOUBLE PRECISION USING locked_points::DOUBLE PRECISION;"))
                if missing_t:
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS published_at TIMESTAMP;"))
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS locked_points DOUBLE PRECISION;"))
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS is_collective BOOLEAN DEFAULT FALSE NOT NULL;"))
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS collective_completions TEXT;"))
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS labels TEXT;"))
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS contributors TEXT;"))
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS urgency_score INTEGER DEFAULT 5;"))
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS needs_review BOOLEAN DEFAULT FALSE NOT NULL;"))
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS reviewed_by VARCHAR(100);"))
                    conn.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS reviewed_at TIMESTAMP;"))
                    if "urgency_score" in missing_t:
                        conn.execute(text("""
                            UPDATE tasks
                            SET urgency_score = CASE
                                WHEN LOWER(COALESCE(priority, '')) IN ('immédiate', 'immediate', 'critique', 'urgent', 'urgente') THEN 9
                                WHEN LOWER(COALESCE(priority, '')) IN ('rapide', 'haute', 'high', 'élevée', 'elevee') THEN 7
                                WHEN LOWER(COALESCE(priority, '')) IN ('sans urgence', 'planifié', 'planifie', 'basse', 'low', 'faible') THEN 2
                                ELSE 5
                            END;
                        """))
                    conn.execute(text("""
                        UPDATE tasks
                        SET published_at = created_at
                        WHERE published_at IS NULL
                          AND UPPER(COALESCE(status, '')) IN ('EN_COURS', 'A_FAIRE', 'TODO');
                    """))
                if missing_m:
                    if "include_in_leaderboard" in missing_m:
                        conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS include_in_leaderboard BOOLEAN DEFAULT TRUE NOT NULL;"))
                        conn.execute(text("""
                            UPDATE members
                            SET include_in_leaderboard = FALSE, was_last_in_leaderboard = FALSE
                            WHERE LOWER(COALESCE(prenom, '')) LIKE 'fr%d%ric%'
                               OR LOWER(COALESCE(name, '')) LIKE '%fr%d%ric%'
                               OR LOWER(COALESCE(prenom, '')) IN ('maman', 'elisabeth', 'élisabeth', 'elizabeth')
                               OR LOWER(COALESCE(name, '')) LIKE '%lisabeth%'
                               OR LOWER(COALESCE(name, '')) LIKE '%lizabeth%'
                               OR LOWER(COALESCE(email, '')) IN ('frdjamet@gmail.com', 'elizabeth_jamet@yahoo.fr', 'elisabeth.jamet@yahoo.fr')
                               OR COALESCE(monthly_contribution, 0) >= 500;
                        """))
                    conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS last_rank_reminder_at TIMESTAMP;"))
                    conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS was_last_in_leaderboard BOOLEAN DEFAULT FALSE NOT NULL;"))
                if missing_r:
                    conn.execute(text("ALTER TABLE reservations ADD COLUMN IF NOT EXISTS stay_reminder_24h_sent_at TIMESTAMP;"))
                conn.commit()

    _TASKS_SHOP_SCHEMA_READY = True
    return True


_ERROR_LOGS_SCHEMA_READY = False


def ensure_error_logs_schema_once(target_engine=None) -> bool:
    """
    Vérification lecture seule (zéro verrou DDL dès que la table existe) de `app_error_logs`.
    Crée la table et ses index uniquement lors du premier démarrage où elle est absente.
    """
    global _ERROR_LOGS_SCHEMA_READY
    if _ERROR_LOGS_SCHEMA_READY:
        return True

    eng = target_engine or engine
    from sqlalchemy import text
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='app_error_logs'")
            ).fetchone()
            if not exists:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS app_error_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        source VARCHAR(60) NOT NULL,
                        severity VARCHAR(20) NOT NULL DEFAULT 'error',
                        endpoint VARCHAR(255),
                        http_method VARCHAR(16),
                        status_code INTEGER,
                        error_type VARCHAR(120),
                        message TEXT NOT NULL,
                        stack_trace TEXT,
                        context_json TEXT,
                        member_id INTEGER,
                        member_name VARCHAR(120),
                        user_agent VARCHAR(300),
                        page_url VARCHAR(500),
                        resolved BOOLEAN NOT NULL DEFAULT 0,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                """))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_app_error_logs_created_at ON app_error_logs (created_at);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_app_error_logs_source ON app_error_logs (source);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_app_error_logs_resolved ON app_error_logs (resolved);"))
                conn.commit()
        else:
            exists = conn.execute(text("""
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_name = 'app_error_logs'
            """)).fetchone()
            if not exists:
                conn.execute(text("SET LOCAL lock_timeout = '5s';"))
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS app_error_logs (
                        id SERIAL PRIMARY KEY,
                        source VARCHAR(60) NOT NULL,
                        severity VARCHAR(20) NOT NULL DEFAULT 'error',
                        endpoint VARCHAR(255),
                        http_method VARCHAR(16),
                        status_code INTEGER,
                        error_type VARCHAR(120),
                        message TEXT NOT NULL,
                        stack_trace TEXT,
                        context_json TEXT,
                        member_id INTEGER,
                        member_name VARCHAR(120),
                        user_agent VARCHAR(300),
                        page_url VARCHAR(500),
                        resolved BOOLEAN NOT NULL DEFAULT FALSE,
                        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                """))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_app_error_logs_created_at ON app_error_logs (created_at);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_app_error_logs_source ON app_error_logs (source);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_app_error_logs_resolved ON app_error_logs (resolved);"))
                conn.commit()

    _ERROR_LOGS_SCHEMA_READY = True
    return True


_EMAIL_PREVIEW_SCHEMA_READY = False


def ensure_email_preview_schema_once(target_engine=None) -> bool:
    """
    Vérification lecture seule (zéro verrou DDL dès que la table existe) de `email_preview_logs`.
    Lors de la toute première création de la table (migration v1.1.0), applique aussi une unique fois
    la politique parentale facultative (Élisabeth & Frédéric : include_in_leaderboard = FALSE, zéro relance)
    sur les bases déjà migrées auparavant, sans jamais écraser un réglage ultérieur du coordinateur.
    """
    global _EMAIL_PREVIEW_SCHEMA_READY
    if _EMAIL_PREVIEW_SCHEMA_READY:
        return True

    eng = target_engine or engine
    from sqlalchemy import text
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            exists = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='email_preview_logs'")
            ).fetchone()
            if not exists:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS email_preview_logs (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        trigger_action VARCHAR(100) NOT NULL,
                        trigger_source VARCHAR(100),
                        subject VARCHAR(400) NOT NULL,
                        recipients_json TEXT NOT NULL DEFAULT '[]',
                        recipients_names_json TEXT NOT NULL DEFAULT '[]',
                        html_content TEXT NOT NULL DEFAULT '',
                        status VARCHAR(40) NOT NULL DEFAULT 'preview_only',
                        reason TEXT,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                """))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_email_preview_logs_created_at ON email_preview_logs (created_at);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_email_preview_logs_trigger ON email_preview_logs (trigger_action);"))
                # Migration unique v1.1.0 : les deux parents (Élisabeth & Frédéric) en participation purement facultative
                has_members = conn.execute(
                    text("SELECT name FROM sqlite_master WHERE type='table' AND name='members'")
                ).fetchone()
                if has_members:
                    existing_m_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(members)")).fetchall()}
                    if "include_in_leaderboard" in existing_m_cols:
                        conn.execute(text("""
                            UPDATE members
                            SET include_in_leaderboard = 0, was_last_in_leaderboard = 0
                            WHERE LOWER(COALESCE(prenom, '')) LIKE 'fr%d%ric%'
                               OR LOWER(COALESCE(name, '')) LIKE '%fr%d%ric%'
                               OR LOWER(COALESCE(prenom, '')) IN ('maman', 'elisabeth', 'élisabeth', 'elizabeth')
                               OR LOWER(COALESCE(name, '')) LIKE '%lisabeth%'
                               OR LOWER(COALESCE(name, '')) LIKE '%lizabeth%'
                               OR LOWER(COALESCE(email, '')) IN ('frdjamet@gmail.com', 'elizabeth_jamet@yahoo.fr', 'elisabeth.jamet@yahoo.fr')
                               OR COALESCE(monthly_contribution, 0) >= 500;
                        """))
                conn.commit()
        else:
            exists = conn.execute(text("""
                SELECT 1
                FROM information_schema.tables
                WHERE table_schema = current_schema()
                  AND table_name = 'email_preview_logs'
            """)).fetchone()
            if not exists:
                conn.execute(text("SET LOCAL lock_timeout = '5s';"))
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS email_preview_logs (
                        id SERIAL PRIMARY KEY,
                        trigger_action VARCHAR(100) NOT NULL,
                        trigger_source VARCHAR(100),
                        subject VARCHAR(400) NOT NULL,
                        recipients_json TEXT NOT NULL DEFAULT '[]',
                        recipients_names_json TEXT NOT NULL DEFAULT '[]',
                        html_content TEXT NOT NULL DEFAULT '',
                        status VARCHAR(40) NOT NULL DEFAULT 'preview_only',
                        reason TEXT,
                        created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                """))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_email_preview_logs_created_at ON email_preview_logs (created_at);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_email_preview_logs_trigger ON email_preview_logs (trigger_action);"))
                # Migration unique v1.1.0 : les deux parents (Élisabeth & Frédéric) en participation purement facultative
                has_col = conn.execute(text("""
                    SELECT 1 FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'members'
                      AND column_name = 'include_in_leaderboard'
                """)).fetchone()
                if has_col:
                    conn.execute(text("""
                        UPDATE members
                        SET include_in_leaderboard = FALSE, was_last_in_leaderboard = FALSE
                        WHERE LOWER(COALESCE(prenom, '')) LIKE 'fr%d%ric%'
                           OR LOWER(COALESCE(name, '')) LIKE '%fr%d%ric%'
                           OR LOWER(COALESCE(prenom, '')) IN ('maman', 'elisabeth', 'élisabeth', 'elizabeth')
                           OR LOWER(COALESCE(name, '')) LIKE '%lisabeth%'
                           OR LOWER(COALESCE(name, '')) LIKE '%lizabeth%'
                           OR LOWER(COALESCE(email, '')) IN ('frdjamet@gmail.com', 'elizabeth_jamet@yahoo.fr', 'elisabeth.jamet@yahoo.fr')
                           OR COALESCE(monthly_contribution, 0) >= 500;
                    """))
                conn.commit()

    _EMAIL_PREVIEW_SCHEMA_READY = True
    return True


_TRICOUNT_SCHEMA_READY = False


def ensure_tricount_schema_once(target_engine=None) -> bool:
    """
    Vérification lecture seule (zéro verrou DDL dès que le schéma existe) des tables
    Tricount par séjour/événement (`tricount_groups`, `tricount_participants`, `tricount_expenses`)
    et de la colonne `members.iban`.
    """
    global _TRICOUNT_SCHEMA_READY
    if _TRICOUNT_SCHEMA_READY:
        return True

    eng = target_engine or engine
    from sqlalchemy import text
    with eng.connect() as conn:
        if eng.dialect.name == "sqlite":
            has_members = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='members'")
            ).fetchone()
            if has_members:
                existing_m_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(members)")).fetchall()}
                if "iban" not in existing_m_cols:
                    conn.execute(text("ALTER TABLE members ADD COLUMN iban VARCHAR(64);"))
                if "iban_holder_name" not in existing_m_cols:
                    conn.execute(text("ALTER TABLE members ADD COLUMN iban_holder_name VARCHAR(160);"))
                conn.commit()

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS tricount_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title VARCHAR(255) NOT NULL,
                    description TEXT,
                    reservation_id INTEGER REFERENCES reservations(id) ON DELETE SET NULL,
                    created_by_member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
                    status VARCHAR(30) NOT NULL DEFAULT 'open',
                    invite_token VARCHAR(64) UNIQUE,
                    email_notified_at DATETIME,
                    all_validated_at DATETIME,
                    all_validated_notified_at DATETIME,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """))
            existing_g_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(tricount_groups)")).fetchall()}
            if "invite_token" not in existing_g_cols:
                conn.execute(text("ALTER TABLE tricount_groups ADD COLUMN invite_token VARCHAR(64);"))
            if "all_validated_at" not in existing_g_cols:
                conn.execute(text("ALTER TABLE tricount_groups ADD COLUMN all_validated_at DATETIME;"))
            if "all_validated_notified_at" not in existing_g_cols:
                conn.execute(text("ALTER TABLE tricount_groups ADD COLUMN all_validated_notified_at DATETIME;"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_groups_res ON tricount_groups (reservation_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_groups_created_at ON tricount_groups (created_at);"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_tricount_groups_invite_token ON tricount_groups (invite_token) WHERE invite_token IS NOT NULL;"))

            conn.execute(text("""
                CREATE TABLE IF NOT EXISTS tricount_participants (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    group_id INTEGER NOT NULL REFERENCES tricount_groups(id) ON DELETE CASCADE,
                    member_id INTEGER REFERENCES members(id) ON DELETE CASCADE,
                    display_name VARCHAR(120) NOT NULL,
                    email VARCHAR(255),
                    is_external BOOLEAN NOT NULL DEFAULT 0,
                    invite_token VARCHAR(64) UNIQUE,
                    iban VARCHAR(64),
                    iban_holder_name VARCHAR(160),
                    expenses_validated_at DATETIME,
                    last_validation_reminder_at DATETIME,
                    created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
            """))
            existing_p_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(tricount_participants)")).fetchall()}
            if "iban_holder_name" not in existing_p_cols:
                conn.execute(text("ALTER TABLE tricount_participants ADD COLUMN iban_holder_name VARCHAR(160);"))
            if "expenses_validated_at" not in existing_p_cols:
                conn.execute(text("ALTER TABLE tricount_participants ADD COLUMN expenses_validated_at DATETIME;"))
            if "last_validation_reminder_at" not in existing_p_cols:
                conn.execute(text("ALTER TABLE tricount_participants ADD COLUMN last_validation_reminder_at DATETIME;"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_participants_group ON tricount_participants (group_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_participants_member ON tricount_participants (member_id);"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_tricount_participants_token ON tricount_participants (invite_token) WHERE invite_token IS NOT NULL;"))

            has_tricount = conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='tricount_expenses'")
            ).fetchone()
            if not has_tricount:
                conn.execute(text("""
                    CREATE TABLE IF NOT EXISTS tricount_expenses (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        group_id INTEGER REFERENCES tricount_groups(id) ON DELETE CASCADE,
                        title VARCHAR(255) NOT NULL,
                        amount FLOAT NOT NULL,
                        expense_date VARCHAR(20) NOT NULL,
                        paid_by_member_id INTEGER REFERENCES members(id) ON DELETE CASCADE,
                        paid_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE CASCADE,
                        participants_json TEXT NOT NULL DEFAULT '[]',
                        participant_ids_json TEXT,
                        entry_type VARCHAR(20) NOT NULL DEFAULT 'expense',
                        reservation_id INTEGER REFERENCES reservations(id) ON DELETE SET NULL,
                        created_by_member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
                        created_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE SET NULL,
                        debtor_confirmed_at DATETIME,
                        creditor_confirmed_at DATETIME,
                        disputed_at DATETIME,
                        disputed_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE SET NULL,
                        created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
                    );
                """))
            else:
                existing_e_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(tricount_expenses)")).fetchall()}
                if "group_id" not in existing_e_cols:
                    conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN group_id INTEGER REFERENCES tricount_groups(id) ON DELETE CASCADE;"))
                if "paid_by_participant_id" not in existing_e_cols:
                    conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN paid_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE CASCADE;"))
                if "participant_ids_json" not in existing_e_cols:
                    conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN participant_ids_json TEXT;"))
                if "created_by_participant_id" not in existing_e_cols:
                    conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN created_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE SET NULL;"))
                added_conf_cols = False
                if "debtor_confirmed_at" not in existing_e_cols:
                    conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN debtor_confirmed_at DATETIME;"))
                    added_conf_cols = True
                if "creditor_confirmed_at" not in existing_e_cols:
                    conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN creditor_confirmed_at DATETIME;"))
                    added_conf_cols = True
                if "disputed_at" not in existing_e_cols:
                    conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN disputed_at DATETIME;"))
                if "disputed_by_participant_id" not in existing_e_cols:
                    conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN disputed_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE SET NULL;"))
                if added_conf_cols:
                    conn.execute(text("""
                        UPDATE tricount_expenses
                        SET debtor_confirmed_at = COALESCE(debtor_confirmed_at, created_at),
                            creditor_confirmed_at = COALESCE(creditor_confirmed_at, created_at)
                        WHERE LOWER(COALESCE(entry_type, '')) = 'settlement'
                          AND debtor_confirmed_at IS NULL
                          AND creditor_confirmed_at IS NULL;
                    """))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_expenses_group ON tricount_expenses (group_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_expenses_paid_by ON tricount_expenses (paid_by_member_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_expenses_paid_by_part ON tricount_expenses (paid_by_participant_id);"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_expenses_created_at ON tricount_expenses (created_at);"))
            conn.commit()
        else:
            existing_member_cols = {
                r[0]
                for r in conn.execute(text("""
                    SELECT column_name
                    FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'members'
                      AND column_name IN ('iban', 'iban_holder_name')
                """)).fetchall()
            }
            existing_tables = {
                r[0]
                for r in conn.execute(text("""
                    SELECT table_name
                    FROM information_schema.tables
                    WHERE table_schema = current_schema()
                      AND table_name IN ('tricount_groups', 'tricount_participants', 'tricount_expenses')
                """)).fetchall()
            }
            existing_group_cols = set()
            if "tricount_groups" in existing_tables:
                existing_group_cols = {
                    r[0]
                    for r in conn.execute(text("""
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema = current_schema()
                          AND table_name = 'tricount_groups'
                    """)).fetchall()
                }
            existing_part_cols = set()
            if "tricount_participants" in existing_tables:
                existing_part_cols = {
                    r[0]
                    for r in conn.execute(text("""
                        SELECT column_name
                        FROM information_schema.columns
                        WHERE table_schema = current_schema()
                          AND table_name = 'tricount_participants'
                    """)).fetchall()
                }
            existing_exp_cols = {}
            if "tricount_expenses" in existing_tables:
                for r in conn.execute(text("""
                    SELECT column_name, is_nullable
                    FROM information_schema.columns
                    WHERE table_schema = current_schema()
                      AND table_name = 'tricount_expenses'
                """)).fetchall():
                    existing_exp_cols[r[0]] = r[1]

            needs_ddl = (
                "iban" not in existing_member_cols
                or "iban_holder_name" not in existing_member_cols
                or "tricount_groups" not in existing_tables
                or "tricount_participants" not in existing_tables
                or "tricount_expenses" not in existing_tables
                or "invite_token" not in existing_group_cols
                or "all_validated_at" not in existing_group_cols
                or "all_validated_notified_at" not in existing_group_cols
                or "iban_holder_name" not in existing_part_cols
                or "expenses_validated_at" not in existing_part_cols
                or "last_validation_reminder_at" not in existing_part_cols
                or "group_id" not in existing_exp_cols
                or "paid_by_participant_id" not in existing_exp_cols
                or "participant_ids_json" not in existing_exp_cols
                or "created_by_participant_id" not in existing_exp_cols
                or "debtor_confirmed_at" not in existing_exp_cols
                or "creditor_confirmed_at" not in existing_exp_cols
                or "disputed_at" not in existing_exp_cols
                or "disputed_by_participant_id" not in existing_exp_cols
                or existing_exp_cols.get("paid_by_member_id") == "NO"
            )

            if needs_ddl:
                conn.execute(text("SET LOCAL lock_timeout = '5s';"))
                if "iban" not in existing_member_cols:
                    conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS iban VARCHAR(64);"))
                if "iban_holder_name" not in existing_member_cols:
                    conn.execute(text("ALTER TABLE members ADD COLUMN IF NOT EXISTS iban_holder_name VARCHAR(160);"))
                if "tricount_groups" not in existing_tables:
                    conn.execute(text("""
                        CREATE TABLE IF NOT EXISTS tricount_groups (
                            id SERIAL PRIMARY KEY,
                            title VARCHAR(255) NOT NULL,
                            description TEXT,
                            reservation_id INTEGER REFERENCES reservations(id) ON DELETE SET NULL,
                            created_by_member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
                            status VARCHAR(30) NOT NULL DEFAULT 'open',
                            invite_token VARCHAR(64) UNIQUE,
                            email_notified_at TIMESTAMP,
                            all_validated_at TIMESTAMP,
                            all_validated_notified_at TIMESTAMP,
                            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                        );
                    """))
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_groups_res ON tricount_groups (reservation_id);"))
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_groups_created_at ON tricount_groups (created_at);"))
                else:
                    if "invite_token" not in existing_group_cols:
                        conn.execute(text("ALTER TABLE tricount_groups ADD COLUMN IF NOT EXISTS invite_token VARCHAR(64);"))
                    if "all_validated_at" not in existing_group_cols:
                        conn.execute(text("ALTER TABLE tricount_groups ADD COLUMN IF NOT EXISTS all_validated_at TIMESTAMP;"))
                    if "all_validated_notified_at" not in existing_group_cols:
                        conn.execute(text("ALTER TABLE tricount_groups ADD COLUMN IF NOT EXISTS all_validated_notified_at TIMESTAMP;"))
                conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_tricount_groups_invite_token ON tricount_groups (invite_token) WHERE invite_token IS NOT NULL;"))
                if "tricount_participants" not in existing_tables:
                    conn.execute(text("""
                        CREATE TABLE IF NOT EXISTS tricount_participants (
                            id SERIAL PRIMARY KEY,
                            group_id INTEGER NOT NULL REFERENCES tricount_groups(id) ON DELETE CASCADE,
                            member_id INTEGER REFERENCES members(id) ON DELETE CASCADE,
                            display_name VARCHAR(120) NOT NULL,
                            email VARCHAR(255),
                            is_external BOOLEAN NOT NULL DEFAULT FALSE,
                            invite_token VARCHAR(64) UNIQUE,
                            iban VARCHAR(64),
                            iban_holder_name VARCHAR(160),
                            expenses_validated_at TIMESTAMP,
                            last_validation_reminder_at TIMESTAMP,
                            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                        );
                    """))
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_participants_group ON tricount_participants (group_id);"))
                    conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_participants_member ON tricount_participants (member_id);"))
                    conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_tricount_participants_token ON tricount_participants (invite_token) WHERE invite_token IS NOT NULL;"))
                else:
                    if "iban_holder_name" not in existing_part_cols:
                        conn.execute(text("ALTER TABLE tricount_participants ADD COLUMN IF NOT EXISTS iban_holder_name VARCHAR(160);"))
                    if "expenses_validated_at" not in existing_part_cols:
                        conn.execute(text("ALTER TABLE tricount_participants ADD COLUMN IF NOT EXISTS expenses_validated_at TIMESTAMP;"))
                    if "last_validation_reminder_at" not in existing_part_cols:
                        conn.execute(text("ALTER TABLE tricount_participants ADD COLUMN IF NOT EXISTS last_validation_reminder_at TIMESTAMP;"))
                if "tricount_expenses" not in existing_tables:
                    conn.execute(text("""
                        CREATE TABLE IF NOT EXISTS tricount_expenses (
                            id SERIAL PRIMARY KEY,
                            group_id INTEGER REFERENCES tricount_groups(id) ON DELETE CASCADE,
                            title VARCHAR(255) NOT NULL,
                            amount DOUBLE PRECISION NOT NULL,
                            expense_date VARCHAR(20) NOT NULL,
                            paid_by_member_id INTEGER REFERENCES members(id) ON DELETE CASCADE,
                            paid_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE CASCADE,
                            participants_json TEXT NOT NULL DEFAULT '[]',
                            participant_ids_json TEXT,
                            entry_type VARCHAR(20) NOT NULL DEFAULT 'expense',
                            reservation_id INTEGER REFERENCES reservations(id) ON DELETE SET NULL,
                            created_by_member_id INTEGER REFERENCES members(id) ON DELETE SET NULL,
                            created_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE SET NULL,
                            debtor_confirmed_at TIMESTAMP,
                            creditor_confirmed_at TIMESTAMP,
                            disputed_at TIMESTAMP,
                            disputed_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE SET NULL,
                            created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
                        );
                    """))
                else:
                    if "group_id" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN IF NOT EXISTS group_id INTEGER REFERENCES tricount_groups(id) ON DELETE CASCADE;"))
                    if "paid_by_participant_id" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN IF NOT EXISTS paid_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE CASCADE;"))
                    if "participant_ids_json" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN IF NOT EXISTS participant_ids_json TEXT;"))
                    if "created_by_participant_id" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN IF NOT EXISTS created_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE SET NULL;"))
                    added_conf_cols = False
                    if "debtor_confirmed_at" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN IF NOT EXISTS debtor_confirmed_at TIMESTAMP;"))
                        added_conf_cols = True
                    if "creditor_confirmed_at" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN IF NOT EXISTS creditor_confirmed_at TIMESTAMP;"))
                        added_conf_cols = True
                    if "disputed_at" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN IF NOT EXISTS disputed_at TIMESTAMP;"))
                    if "disputed_by_participant_id" not in existing_exp_cols:
                        conn.execute(text("ALTER TABLE tricount_expenses ADD COLUMN IF NOT EXISTS disputed_by_participant_id INTEGER REFERENCES tricount_participants(id) ON DELETE SET NULL;"))
                    if added_conf_cols:
                        conn.execute(text("""
                            UPDATE tricount_expenses
                            SET debtor_confirmed_at = COALESCE(debtor_confirmed_at, created_at),
                                creditor_confirmed_at = COALESCE(creditor_confirmed_at, created_at)
                            WHERE LOWER(COALESCE(entry_type, '')) = 'settlement'
                              AND debtor_confirmed_at IS NULL
                              AND creditor_confirmed_at IS NULL;
                        """))
                    if existing_exp_cols.get("paid_by_member_id") == "NO":
                        conn.execute(text("ALTER TABLE tricount_expenses ALTER COLUMN paid_by_member_id DROP NOT NULL;"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_expenses_group ON tricount_expenses (group_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_expenses_paid_by ON tricount_expenses (paid_by_member_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_expenses_paid_by_part ON tricount_expenses (paid_by_participant_id);"))
                conn.execute(text("CREATE INDEX IF NOT EXISTS ix_tricount_expenses_created_at ON tricount_expenses (created_at);"))
                conn.commit()

    _TRICOUNT_SCHEMA_READY = True
    return True


# Auto-migration au chargement du module (sauf sur Vercel pour éviter les verrous concurrents)
if not os.getenv("VERCEL"):
    try:
        init_db(engine)
    except Exception:
        pass

def get_db():
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


