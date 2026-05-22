import streamlit as st
import pandas as pd
import numpy as np
import io

st.title("Strategy Checker")
# ================= FILES ================= #
running_file = st.file_uploader("Running Users")
users_file = st.file_uploader("UserSetting")
strategy_file = st.file_uploader("Strategy File")

strategy = st.selectbox(
    "Choose Strategy",
    ["NF1DTE", "NF4DTE", "SX1DTE", "SX4DTE"]
)
run = st.button("Run Checker")

def read(file):
    if file.name.endswith(".csv"):
        raw = file.getvalue().decode("utf-8-sig", errors="replace")
        data = "\n".join(
            line for line in raw.splitlines()
            if not line.lstrip().startswith("#")
        )
        df = pd.read_csv(
            io.StringIO(data),
            on_bad_lines="skip",
            index_col=False,
            low_memory=False
        )
    else:
        df = pd.read_excel(file)

    df.columns = (
        df.columns.astype(str)
        .str.strip()
        .str.replace(" ", "_", regex=False)
        .str.replace("-", "_", regex=False)
        .str.replace("(", "", regex=False)
        .str.replace(")", "", regex=False)
        .str.upper()
    )
    return df

def col(df, *keys):
    exact = "_".join(keys)
    if exact in df.columns:
        return exact
    for c in df.columns:
        if all(k in c for k in keys):
            return c

def parse_number(series):
    text = series.astype("string").str.upper().str.strip()
    multiplier = pd.Series(1, index=series.index, dtype="float64")
    multiplier = multiplier.mask(text.str.contains(r"\b(CR|CRORE)\b", na=False), 10000000)
    multiplier = multiplier.mask(text.str.contains(r"\b(L|LAC|LAKH)\b", na=False), 100000)
    number = pd.to_numeric(
        text.str.replace(r"[^\d.\-]", "", regex=True).replace("", pd.NA),
        errors="coerce"
    )
    return number * multiplier

def clean_number(series):
    return parse_number(series).fillna(0)

def clean_key(series):
    return series.astype(str).str.strip().str.upper()

def telegram_cols(df):
    candidates = [
        c for c in df.columns
        if "TELEGRAM" in c or c in ["TG", "TG_ID", "TGID"]
    ]
    preferred = [
        c for c in [
            "TELEGRAM_ID",
            "TELEGRAM_IDS",
            "TELEGRAMID",
            "TELEGRAMIDS",
            "TG_ID",
            "TGID",
            "TG",
        ]
        if c in candidates
    ]
    return preferred + [c for c in candidates if c not in preferred]

def is_boolean_series(series):
    values = set(series.dropna().astype(str).str.upper().str.strip().unique())
    return bool(values) and values.issubset({"TRUE", "FALSE", "YES", "NO", "1", "0"})

def display_alias_col(df, user_alias_col, enabled_candidate):
    if user_alias_col and user_alias_col in df.columns:
        return user_alias_col
    alias_cols = [c for c in df.columns if "ALIAS" in c]
    if alias_cols:
        return alias_cols[0]
    if enabled_candidate and enabled_candidate in df.columns and not is_boolean_series(df[enabled_candidate]):
        return enabled_candidate
    return user_alias_col

if run and running_file and users_file and strategy_file:
    try:
        # Read Files
        r = read(running_file)
        u = read(users_file)
        s = read(strategy_file)

        # Parse Strategy File - Extract User IDs and Multipliers
        strategy_tag_col = col(s, "STRATEGY")
        user_account_col = col(s, "USER", "ACCOUNT")
        
        # Get the row for selected strategy
        strategy_row = s[s[strategy_tag_col] == strategy] if strategy_tag_col else None
        strategy_users = {}
        
        if strategy_row is not None and len(strategy_row) > 0 and user_account_col:
            user_account_str = strategy_row.iloc[0][user_account_col]
            # Parse format: USER_ID=MULTIPLIER;USER_ID=MULTIPLIER;USER_ID
            if pd.notna(user_account_str):
                user_entries = str(user_account_str).split(";")
                for entry in user_entries:
                    entry = entry.strip()
                    if "=" in entry:
                        user_id, mult = entry.split("=", 1)
                        strategy_users[user_id.strip().upper()] = int(mult.strip())
                    else:
                        strategy_users[entry.upper()] = None  # User ID without multiplier

        # Auto Columns
        r_user = col(r, "USER")  # USERID from running users
        u_user = col(u, "USER", "ID")  # USER_ID from user settings
        
        enabled_col = "ENABLED" if "ENABLED" in u.columns else col(u, "ENABLED")
        alloc = col(r, "ALLOCATION")
        tele_columns = telegram_cols(u)
        multi = col(u, "QTY", "MULTIPLIER")
        alias = col(u, "USER", "ALIAS")  # USER_ALIAS from user settings
        output_alias = display_alias_col(u, alias, enabled_col)

        # Validate columns
        missing = []
        if not r_user: missing.append(f"USERID in Running Users file. Found: {list(r.columns)}")
        if not u_user: missing.append(f"USER_ID in UserSetting file. Found: {list(u.columns)}")
        if not alloc: missing.append(f"ALLOCATION in Running Users file. Found: {list(r.columns)}")
        if not tele_columns: missing.append(f"TELEGRAM_ID in UserSetting file. Found: {list(u.columns)}")
        if not multi and not strategy_users: missing.append(f"MULTIPLIER in UserSetting file. Found: {list(u.columns)}")
        if not alias: missing.append(f"ALIAS in UserSetting file. Found: {list(u.columns)}")
        
        if missing:
            st.error("Missing columns:\n" + "\n".join(missing))
            st.stop()

        if tele_columns:
            st.info("Telegram column from UserSetting: " + tele_columns[0])

        # Clean IDs
        for df, c in [(r, r_user), (u, u_user), (u, alias), (u, output_alias)]:
            df[c] = df[c].astype(str).str.strip()

        user_match_col = u_user if u_user and u_user in u.columns else alias

        # Filter users based on strategy if strategy data found
        if strategy_users:
            u = u[clean_key(u[user_match_col]).isin(strategy_users.keys())].copy()

        # Enabled is kept for reference only. It does not decide the final match.
        if enabled_col and enabled_col in u.columns and is_boolean_series(u[enabled_col]):
            u["ENABLED"] = u[enabled_col].astype(str).str.upper().str.strip()
        else:
            u["ENABLED"] = "TRUE"

        # Allocation Match
        if alloc and alloc in r.columns:
            r[alloc] = clean_number(r[alloc])
            amap = dict(zip(clean_key(r[r_user]), r[alloc]))
            u["MATCHED_ALLOCATION"] = clean_key(u[user_match_col]).map(amap)
            if alias and alias in u.columns:
                u["MATCHED_ALLOCATION"] = u["MATCHED_ALLOCATION"].fillna(
                    clean_key(u[alias]).map(amap)
                )
            u["MATCHED_ALLOCATION"] = u["MATCHED_ALLOCATION"].fillna(0).astype(float)
        else:
            u["MATCHED_ALLOCATION"] = 0

        # Telegram Match: Running Users allocation / 100 must match UserSetting Telegram ID.
        telegram_raw = u[tele_columns[0]].astype("string").str.strip()
        u["TELEGRAM_RAW"] = telegram_raw.mask(telegram_raw.isin(["", "nan", "NaN", "<NA>"]), "")
        u["TELEGRAM_VALUE"] = parse_number(u["TELEGRAM_RAW"])
        u["EXPECTED_TELEGRAM_ID"] = u["MATCHED_ALLOCATION"] / 100
        u["TELEGRAM_MATCHED"] = (
            u["MATCHED_ALLOCATION"].gt(0)
            & u["TELEGRAM_VALUE"].notna()
            & u["EXPECTED_TELEGRAM_ID"].round(0).eq(u["TELEGRAM_VALUE"].round(0))
        )
        u["TELEGRAM_MATCH"] = u["TELEGRAM_MATCHED"].map({True: "Matched", False: "NOT Matched"})

        # Multiplier Logic
        base_allocation = 5000000 if strategy in ["NF1DTE", "SX1DTE"] else 10000000
        multiplier_step = 10000000
        allocation_values = u["MATCHED_ALLOCATION"].astype(float)
        u["CALCULATED_MULTIPLIER"] = np.where(
            allocation_values < base_allocation,
            0,
            np.maximum(
                1,
                np.ceil((allocation_values - base_allocation) / multiplier_step)
            )
        ).astype(float)

        # Strategy Multiplier - from strategy file or user settings
        if strategy_users:
            strategy_multiplier = clean_key(u[user_match_col]).map(strategy_users)
            u["STRATEGY_MULTIPLIER"] = strategy_multiplier.where(
                strategy_multiplier.notna(),
                u["CALCULATED_MULTIPLIER"]
            ).astype(float)
        elif multi and multi in u.columns:
            u["STRATEGY_MULTIPLIER"] = clean_number(u[multi]).astype(float)
        else:
            u["STRATEGY_MULTIPLIER"] = 0
        # Final Status
        u["MULTIPLIER_MATCHED"] = (
            u["CALCULATED_MULTIPLIER"].astype(int)
            == u["STRATEGY_MULTIPLIER"].astype(int)
        )
        u["FINAL_STATUS"] = (
            u["TELEGRAM_MATCHED"] & u["MULTIPLIER_MATCHED"]
        ).map({True: "Matched", False: "NOT Matched"})

        # Output
        final = pd.DataFrame({
            "MATCH": u["FINAL_STATUS"],
            "User Type": u[user_match_col],
            "alias": u[output_alias],
            "allocation": u["MATCHED_ALLOCATION"].round(0).astype(int),
            "Telegram": u["TELEGRAM_RAW"],
            f"{strategy}_Calculated allocation": u["CALCULATED_MULTIPLIER"].round(0).astype(int),
            f"{strategy}_Stoxo calculation": u["STRATEGY_MULTIPLIER"].round(0).astype(int),
        })
        st.success("Checker Completed")
        st.dataframe(
            final,
            use_container_width=True
        )
        final.to_csv("output.csv", index=False)

        st.download_button(
            "Download Result",
            open("output.csv", "rb"),
            file_name="output.csv"
        )
    except Exception as e:
        st.error(f"Error : {e}")
