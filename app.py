
import streamlit as st
import pandas as pd
import requests
import zipfile
from io import BytesIO, StringIO
from bs4 import BeautifulSoup
import re

# ============================================================
# TRADEWATCH CANADA
# ============================================================

st.set_page_config(
    page_title="TradeWatch Canada",
    page_icon="🍁",
    layout="wide"
)
# ============================================================
# PASSWORD PROTECTION
# ============================================================

def check_password():

    if st.session_state.get("authenticated", False):
        return True

    st.title("🍁 TradeWatch Canada")
    st.write("Enter the access password to explore the dashboard.")

    password = st.text_input(
        "Access password",
        type="password"
    )

    if st.button("Continue"):
        try:
            correct_password = st.secrets["app_password"]
        except Exception:
            st.error("Password protection is not configured yet.")
            return False

        if password == correct_password:
            st.session_state["authenticated"] = True
            st.rerun()
        else:
            st.error("Incorrect password.")

    return False


if not check_password():
    st.stop()

# ============================================================
# OFFICIAL AND RESEARCH SOURCES
# ============================================================

CANADA_TARIFF_URL = (
    "https://www.canada.ca/en/department-finance/"
    "programs/international-trade-finance-policy/"
    "canadas-response-us-tariffs/"
    "complete-list-us-products-subject-to-counter-tariffs.html"
)

CFIB_URL = "https://www.cfib-fcei.ca/en/site/us-tariffs"

GOVERNMENT_FAQ_URL = (
    "https://www.tradecommissioner.gc.ca/en/market-industry-info/"
    "search-country-region/country/canada-united-states-export/"
    "us-tariffs/answers-common-questions-tariffs.html"
)

GOVERNMENT_SUPPORT_URL = (
    "https://www.tradecommissioner.gc.ca/en/market-industry-info/"
    "search-country-region/country/canada-united-states-export/"
    "us-tariffs/supporting-exporters-through-tariff-challenges.html"
)

STATCAN_TRADE_URL = (
    "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1210017301"
)

STATCAN_CSV_URL = (
    "https://www150.statcan.gc.ca/n1/en/tbl/csv/12100173-eng.zip"
)

STATCAN_EXPORTERS_URL = (
    "https://www150.statcan.gc.ca/n1/daily-quotidien/"
    "260424/t001b-eng.htm"
)

STATCAN_MONTHLY_URL = (
    "https://www150.statcan.gc.ca/t1/tbl1/en/tv.action?pid=1210009901"
)

STATCAN_API_GUIDE = (
    "https://www.statcan.gc.ca/en/developers/wds/user-guide"
)

# ============================================================
# PAGE STYLE
# ============================================================

st.markdown("""
<style>
.stApp {
    background-color: #0b1220;
    color: #f1f5f9;
}

section[data-testid="stSidebar"] {
    background-color: #111c2e;
}

h1, h2, h3 {
    color: #f8fafc;
}

p, label, span {
    color: #dbe4f0;
}

div[data-testid="stMetric"] {
    background-color: #142238;
    border: 1px solid #263b59;
    padding: 16px;
    border-radius: 12px;
}

div[data-testid="stMetricValue"] {
    color: #ffffff;
}

.stButton button {
    border-radius: 8px;
}

small {
    color: #aab8ca;
}
</style>
""", unsafe_allow_html=True)

# ============================================================
# GENERAL HELPERS
# ============================================================

HEADERS = {
    "User-Agent": "Mozilla/5.0 TradeWatchCanada/1.0",
    "Accept": "*/*"
}


def get_webpage(url):
    response = requests.get(
        url,
        headers=HEADERS,
        timeout=60
    )
    response.raise_for_status()
    return response.text


def clean_text(value):
    if pd.isna(value):
        return ""

    return re.sub(r"\s+", " ", str(value)).strip()


def find_column(df, possible_names):
    """
    Find a column using possible words in its name.
    """

    columns = list(df.columns)

    for possible in possible_names:
        for column in columns:
            column_text = clean_text(column).lower()

            if possible.lower() in column_text:
                return column

    return None


def extract_rate(value):
    """
    Extract a percentage from a tariff-rate value.
    """

    text = clean_text(value)

    match = re.search(r"(\d+(?:\.\d+)?)\s*%", text)

    if match:
        return float(match.group(1))

    return None


def identify_industry(code, description=""):
    """
    Approximate industry classification based on HS code.
    These categories are analytical groupings, not official
    government industry classifications.
    """

    code = re.sub(r"\D", "", str(code))
    description = clean_text(description).lower()

    if code.startswith(("72", "73")):
        return "Steel"

    if code.startswith("76"):
        return "Aluminum"

    if code.startswith(("44", "47", "48")):
        return "Forestry and Wood"

    if code.startswith(("01", "02", "03", "04", "07", "08",
                        "10", "11", "12", "17", "19")):
        return "Agriculture and Food"

    if code.startswith("39"):
        return "Plastics"

    if code.startswith(("84", "85")):
        return "Machinery and Electronics"

    if code.startswith(("27", "28", "29")):
        return "Energy and Chemicals"

    if any(word in description for word in ["milk", "cheese", "meat"]):
        return "Agriculture and Food"

    return "Other"


def money_billions(value):
    try:
        return f"${float(value):,.2f}B"
    except (TypeError, ValueError):
        return "N/A"


def standardize_tariff_table(
    raw,
    direction,
    source_name,
    default_origin,
    default_destination
):
    """
    Convert a source table into a common format.
    """

    raw = raw.copy()
    raw.columns = [clean_text(c) for c in raw.columns]

    code_col = find_column(
        raw,
        ["tariff item", "hs code", "htsus", "hs number",
         "tariff classification", "commodity code"]
    )

    description_col = find_column(
        raw,
        ["description", "product", "goods", "commodity"]
    )

    rate_col = find_column(
        raw,
        ["tariff rate", "additional duty", "rate", "duty"]
    )

    date_col = find_column(
        raw,
        ["effective date", "date effective", "start date"]
    )

    expiry_col = find_column(
        raw,
        ["expiry", "expiration", "end date"]
    )

    if code_col is None or description_col is None:
        return pd.DataFrame()

    records = []

    for _, row in raw.iterrows():

        code = clean_text(row.get(code_col, ""))
        description = clean_text(row.get(description_col, ""))

        if not code or not description:
            continue

        if code.lower() in ("nan", "none"):
            continue

        rate = None

        if rate_col is not None:
            rate = extract_rate(row.get(rate_col, ""))

        effective_date = ""

        if date_col is not None:
            effective_date = clean_text(row.get(date_col, ""))

        expiry_date = ""

        if expiry_col is not None:
            expiry_date = clean_text(row.get(expiry_col, ""))

        records.append({
            "Code": code,
            "Description": description,
            "Tariff Rate": rate,
            "Industry": identify_industry(code, description),
            "Direction": direction,
            "Origin": default_origin,
            "Destination": default_destination,
            "Effective Date": effective_date,
            "Expiry": expiry_date,
            "Source": source_name
        })

    return pd.DataFrame(records)


# ============================================================
# CANADIAN COUNTER-TARIFF DATA
# ============================================================

@st.cache_data(ttl=3600)
def load_canadian_tariffs():

    html = get_webpage(CANADA_TARIFF_URL)

    tables = pd.read_html(StringIO(html))

    if not tables:
        raise ValueError(
            "No tariff tables were found on the Government of Canada page."
        )

    frames = []

    for table in tables:

        normalized = standardize_tariff_table(
            table,
            direction="Canadian counter-tariffs",
            source_name="Government of Canada",
            default_origin="United States",
            default_destination="Canada"
        )

        if not normalized.empty:
            frames.append(normalized)

    if not frames:
        raise ValueError(
            "The Canadian tariff table columns could not be identified."
        )

    result = pd.concat(frames, ignore_index=True)

    result = result.drop_duplicates(
        subset=["Code", "Description"]
    )

    return result


# ============================================================
# U.S. TARIFF DATA
# ============================================================

@st.cache_data(ttl=3600)
def load_us_tariffs():

    html = get_webpage(CFIB_URL)

    tables = pd.read_html(StringIO(html))

    if not tables:
        raise ValueError(
            "No tariff tables were found on the CFIB page."
        )

    frames = []

    for table in tables:

        normalized = standardize_tariff_table(
            table,
            direction="U.S. tariffs",
            source_name="CFIB Tariff Finder",
            default_origin="Canada",
            default_destination="United States"
        )

        if not normalized.empty:
            frames.append(normalized)

    if not frames:
        raise ValueError(
            "The CFIB tariff table could not be identified. "
            "The website may have changed its table format."
        )

    result = pd.concat(frames, ignore_index=True)

    result = result.drop_duplicates(
        subset=["Code", "Description"]
    )

    return result


# ============================================================
# STATISTICS CANADA - PROVINCIAL TRADE
# ============================================================

@st.cache_data(ttl=86400)
def load_provincial_trade():

    response = requests.get(
        STATCAN_CSV_URL,
        headers={
            "User-Agent": "Mozilla/5.0 TradeWatchCanada",
            "Accept": "application/zip,application/octet-stream,*/*"
        },
        timeout=180
    )

    response.raise_for_status()

    if not response.content.startswith(b"PK"):
        raise ValueError(
            "Statistics Canada did not return a ZIP file. "
            "The download may be temporarily unavailable."
        )

    with zipfile.ZipFile(BytesIO(response.content)) as archive:

        csv_files = [
            name for name in archive.namelist()
            if name.lower().endswith(".csv")
            and "metadata" not in name.lower()
        ]

        if not csv_files:
            raise ValueError(
                "No data CSV file was found inside the Statistics Canada ZIP."
            )

        with archive.open(csv_files[0]) as csv_file:
            raw = pd.read_csv(
                csv_file,
                low_memory=False
            )

    raw.columns = [
        clean_text(column)
        for column in raw.columns
    ]

    date_col = find_column(
        raw,
        ["ref_date", "reference period"]
    )

    province_col = find_column(
        raw,
        ["geo", "geography"]
    )

    partner_col = find_column(
        raw,
        ["principal trading partners", "trading partner"]
    )

    trade_col = find_column(
        raw,
        ["trade"]
    )

    product_col = find_column(
        raw,
        ["north american product", "napcs", "product sections"]
    )

    value_col = find_column(
        raw,
        ["value"]
    )

    required = {
        "Reference date": date_col,
        "Geography": province_col,
        "Trading partner": partner_col,
        "Trade": trade_col,
        "Product section": product_col,
        "Value": value_col
    }

    missing = [
        name for name, column in required.items()
        if column is None
    ]

    if missing:
        raise ValueError(
            "Statistics Canada data columns could not be identified: "
            + ", ".join(missing)
        )

    data = pd.DataFrame({
        "Reference Date": raw[date_col],
        "Province": raw[province_col],
        "Trading Partner": raw[partner_col],
        "Trade": raw[trade_col],
        "Product Section": raw[product_col],
        "Value": pd.to_numeric(
            raw[value_col],
            errors="coerce"
        )
    })

    data["Year"] = pd.to_numeric(
        data["Reference Date"].astype(str).str[:4],
        errors="coerce"
    )

    data["Trade"] = data["Trade"].astype(str)

    data = data[
        data["Trade"].str.contains(
            "export",
            case=False,
            na=False
        )
    ].copy()

    # Statistics Canada table values are in thousands of dollars.
    # Convert thousands of dollars to billions of dollars.
    data["Value Billions CAD"] = (
        data["Value"] / 1_000_000
    )

    data = data.dropna(
        subset=["Year", "Value Billions CAD"]
    )

    return data


# ============================================================
# 2025 EXPORTER ESTABLISHMENT STATISTICS
# Statistics Canada
# ============================================================

EXPORTER_2025 = pd.DataFrame([
    ["Newfoundland and Labrador", 261, 319, 81.8],
    ["Prince Edward Island", 230, 252, 91.3],
    ["Nova Scotia", 892, 1062, 84.0],
    ["New Brunswick", 801, 869, 92.2],
    ["Quebec", 9041, 10980, 82.3],
    ["Ontario", 19489, 22685, 85.9],
    ["Manitoba", 1709, 1809, 94.5],
    ["Saskatchewan", 1342, 1440, 93.2],
    ["Alberta", 5512, 6186, 89.1],
    ["British Columbia", 6296, 7597, 82.9]
], columns=[
    "Province",
    "Exporters to U.S.",
    "All Exporters",
    "U.S. Exporter Share (%)"
])


# ============================================================
# SIDEBAR NAVIGATION
# ============================================================

st.sidebar.title("🍁 TradeWatch Canada")

st.sidebar.caption(
    "Canada–United States trade and tariff information"
)

page = st.sidebar.radio(
    "Navigation",
    [
        "Dashboard",
        "Tariff Tracker",
        "U.S. Tariff Tracker",
        "Industries",
        "Trade Statistics",
        "Provincial Impact",
        "Sources"
    ]
)

st.sidebar.divider()

st.sidebar.caption(
    "Independent public information project"
)

st.sidebar.caption(
    "Data is provided for informational purposes."
)


# ============================================================
# LOAD DATA
# ============================================================

@st.cache_data(ttl=3600)
def get_canadian_data():
    return load_canadian_tariffs()


@st.cache_data(ttl=3600)
def get_us_data():
    return load_us_tariffs()


# ============================================================
# DASHBOARD
# ============================================================

if page == "Dashboard":

    st.title("🍁 TradeWatch Canada")

    st.subheader(
        "Understanding Canada–United States trade"
    )

    st.write(
        "Explore tariff measures, trade exposure, "
        "industries and provincial connections between Canada "
        "and the United States."
    )

    st.info(
        "Important: Canadian counter-tariffs and U.S. tariffs "
        "are different measures. Their trade directions are "
        "shown separately throughout this website."
    )

    col1, col2 = st.columns(2)

    with col1:
        st.metric(
            "Canadian counter-tariff source",
            "Government of Canada"
        )

        st.write(
            "Measures on U.S.-origin products entering Canada."
        )

    with col2:
        st.metric(
            "U.S. tariff information source",
            "CFIB Tariff Finder"
        )

        st.write(
            "Information about U.S. tariff measures affecting "
            "Canadian-origin products entering the United States."
        )

    st.divider()

    st.subheader("Explore the platform")

    cards = [
        ("Tariff Tracker",
         "Search Canadian counter-tariffs on U.S. goods."),

        ("U.S. Tariff Tracker",
         "Explore U.S. tariff information affecting Canadian exports."),

        ("Industries",
         "Explore the industries connected to tariff records."),

        ("Trade Statistics",
         "Explore provincial merchandise exports and trade partners."),

        ("Provincial Impact",
         "Compare provincial trade exposure and exporters.")
    ]

    for name, description in cards:
        st.markdown(f"**{name}**")
        st.write(description)

    st.divider()

    st.caption(
        "Trade exposure indicators are not direct estimates "
        "of tariff damages, lost jobs or economic losses."
    )


# ============================================================
# CANADIAN TARIFF TRACKER
# ============================================================

elif page == "Tariff Tracker":

    st.title("Canadian Counter-Tariff Tracker")

    st.write(
        "Search Canadian tariffs on specified U.S.-origin "
        "products entering Canada."
    )

    st.warning(
        "Trade direction: United States → Canada. "
        "These are Canadian counter-tariffs, not U.S. tariffs "
        "on Canadian exports."
    )

    try:

        df = get_canadian_data()

        st.metric(
            "Total records available",
            f"{len(df):,}"
        )

        search = st.text_input(
            "Search by product, description or tariff code",
            placeholder="Example: milk, cheese, 0402"
        )

        industries = sorted(
            df["Industry"].dropna().unique()
        )

        selected_industries = st.multiselect(
            "Filter by industry",
            industries,
            default=industries
        )

        filtered = df[
            df["Industry"].isin(selected_industries)
        ].copy()

        if search:
            mask = (
                filtered["Code"].astype(str).str.contains(
                    search,
                    case=False,
                    na=False
                )
                |
                filtered["Description"].astype(str).str.contains(
                    search,
                    case=False,
                    na=False
                )
            )

            filtered = filtered[mask]

        st.subheader("Tariff database")

        st.write(
            f"Matching records: **{len(filtered):,}**"
        )

        display_columns = [
            "Code",
            "Description",
            "Tariff Rate",
            "Industry",
            "Effective Date"
        ]

        st.dataframe(
            filtered[display_columns],
            use_container_width=True,
            hide_index=True
        )

        if not filtered.empty:

            st.subheader("Product details")

            selected = st.selectbox(
                "Select a product",
                filtered.index,
                format_func=lambda i: (
                    str(filtered.loc[i, "Code"])
                    + " — "
                    + str(filtered.loc[i, "Description"])[:90]
                )
            )

            product = filtered.loc[selected]

            c1, c2, c3 = st.columns(3)

            c1.metric(
                "Tariff code",
                str(product["Code"])
            )

            c2.metric(
                "Listed tariff rate",
                (
                    f'{product["Tariff Rate"]:g}%'
                    if pd.notna(product["Tariff Rate"])
                    else "Not identified"
                )
            )

            c3.metric(
                "Industry",
                product["Industry"]
            )

            st.write(
                "**Description:**",
                product["Description"]
            )

            st.write(
                "**Origin:**",
                product["Origin"]
            )

            st.write(
                "**Destination:**",
                product["Destination"]
            )

            st.write(
                "**Effective date:**",
                product["Effective Date"] or "Not specified"
            )

            st.write(
                "**Source:**",
                product["Source"]
            )

            st.caption(
                "Product descriptions are indicative. "
                "Exact tariff treatment depends on the complete "
                "classification, origin rules and applicable "
                "exemptions or relief."
            )

        csv = filtered.to_csv(index=False).encode("utf-8")

        st.download_button(
            "Download Canadian tariff results (CSV)",
            csv,
            "canadian_counter_tariffs.csv",
            "text/csv"
        )

        st.markdown(
            f"[Open the official Government of Canada list]({CANADA_TARIFF_URL})"
        )

    except Exception as error:

        st.error(
            "The Canadian tariff data could not be loaded."
        )

        st.code(str(error))

        st.markdown(
            f"[Open the official tariff source]({CANADA_TARIFF_URL})"
        )


# ============================================================
# U.S. TARIFF TRACKER
# ============================================================

elif page == "U.S. Tariff Tracker":

    st.title("U.S. Tariff Tracker")

    st.write(
        "Explore U.S. tariff information affecting Canadian-origin "
        "products entering the United States."
    )

    st.warning(
        "Trade direction: Canada → United States. "
        "These are U.S. tariffs on Canadian exports, not "
        "Canadian counter-tariffs on U.S. imports."
    )

    st.caption(
        "The CFIB Tariff Finder is a secondary information source. "
        "Verify applicable measures with official U.S. government "
        "sources before making business or customs decisions."
    )

    try:

        df = get_us_data()

        st.metric(
            "Total U.S. tariff records available",
            f"{len(df):,}"
        )

        search = st.text_input(
            "Search by product, description or HTS code",
            placeholder="Example: milk, lumber, 0402"
        )

        industries = sorted(
            df["Industry"].dropna().unique()
        )

        selected_industries = st.multiselect(
            "Filter by industry",
            industries,
            default=industries,
            key="us_industries"
        )

        filtered = df[
            df["Industry"].isin(selected_industries)
        ].copy()

        if search:

            mask = (
                filtered["Code"].astype(str).str.contains(
                    search,
                    case=False,
                    na=False
                )
                |
                filtered["Description"].astype(str).str.contains(
                    search,
                    case=False,
                    na=False
                )
            )

            filtered = filtered[mask]

        st.subheader("U.S. tariff database")

        st.write(
            f"Matching records: **{len(filtered):,}**"
        )

        st.dataframe(
            filtered[
                [
                    "Code",
                    "Description",
                    "Tariff Rate",
                    "Industry",
                    "Effective Date"
                ]
            ],
            use_container_width=True,
            hide_index=True
        )

        if not filtered.empty:

            st.subheader("Product details")

            selected = st.selectbox(
                "Select a product",
                filtered.index,
                format_func=lambda i: (
                    str(filtered.loc[i, "Code"])
                    + " — "
                    + str(filtered.loc[i, "Description"])[:90]
                ),
                key="us_product"
            )

            product = filtered.loc[selected]

            c1, c2, c3 = st.columns(3)

            c1.metric(
                "HTS code",
                str(product["Code"])
            )

            c2.metric(
                "Listed tariff rate",
                (
                    f'{product["Tariff Rate"]:g}%'
                    if pd.notna(product["Tariff Rate"])
                    else "Not identified"
                )
            )

            c3.metric(
                "Industry",
                product["Industry"]
            )

            st.write(
                "**Description:**",
                product["Description"]
            )

            st.write(
                "**Origin:**",
                product["Origin"]
            )

            st.write(
                "**Destination:**",
                product["Destination"]
            )

            st.write(
                "**Effective date:**",
                product["Effective Date"] or "Not specified"
            )

            st.write(
                "**Expiry:**",
                product["Expiry"] or "Not specified"
            )

            st.write(
                "**Source:**",
                product["Source"]
            )

            st.caption(
                "A listed additional tariff rate is not necessarily "
                "the total customs duty. Actual treatment can depend "
                "on the full HTSUS classification, origin rules, "
                "exclusions and other applicable measures."
            )

        csv = filtered.to_csv(index=False).encode("utf-8")

        st.download_button(
            "Download U.S. tariff results (CSV)",
            csv,
            "us_tariff_results.csv",
            "text/csv"
        )

        st.markdown(
            f"[Open the CFIB U.S. tariff information page]({CFIB_URL})"
        )

        st.markdown(
            f"[Read the Government of Canada tariff FAQ]({GOVERNMENT_FAQ_URL})"
        )

    except Exception as error:

        st.error(
            "The U.S. tariff data could not be loaded."
        )

        st.code(str(error))

        st.markdown(
            f"[Open the CFIB tariff information page]({CFIB_URL})"
        )


# ============================================================
# INDUSTRIES
# ============================================================

elif page == "Industries":

    st.title("Industry Explorer")

    st.write(
        "Explore the industries represented in the tariff databases."
    )

    tariff_type = st.radio(
        "Choose a tariff database",
        [
            "Canadian Counter-Tariffs",
            "U.S. Tariffs"
        ],
        horizontal=True
    )

    try:

        if tariff_type == "Canadian Counter-Tariffs":
            df = get_canadian_data()
        else:
            df = get_us_data()

        summary = (
            df.groupby("Industry")
            .size()
            .reset_index(name="Tariff Records")
            .sort_values(
                "Tariff Records",
                ascending=False
            )
        )

        c1, c2 = st.columns(2)

        c1.metric(
            "Industry categories",
            len(summary)
        )

        c2.metric(
            "Total records",
            f"{len(df):,}"
        )

        st.subheader("Records by industry")

        st.bar_chart(
            summary.set_index("Industry")["Tariff Records"]
        )

        selected_industry = st.selectbox(
            "Choose an industry",
            summary["Industry"].tolist()
        )

        industry_data = df[
            df["Industry"] == selected_industry
        ]

        st.subheader(selected_industry)

        st.write(
            f"Records found: **{len(industry_data):,}**"
        )

        st.dataframe(
            industry_data[
                [
                    "Code",
                    "Description",
                    "Tariff Rate",
                    "Effective Date"
                ]
            ],
            use_container_width=True,
            hide_index=True
        )

    except Exception as error:

        st.error(
            "Industry information could not be loaded."
        )

        st.code(str(error))


# ============================================================
# TRADE STATISTICS
# ============================================================

elif page == "Trade Statistics":

    st.title("Canada–U.S. Trade Statistics")

    st.write(
        "Explore Canadian provincial merchandise exports "
        "by trading partner."
    )

    st.info(
        "Statistics Canada trade values describe trade activity. "
        "They are not direct estimates of tariff damages or "
        "economic losses."
    )

    try:

        data = load_provincial_trade()

        available_years = sorted(
            data["Year"].dropna().astype(int).unique(),
            reverse=True
        )

        selected_year = st.selectbox(
            "Select a year",
            available_years
        )

        year_data = data[
            data["Year"] == selected_year
        ].copy()

        provinces = sorted(
            year_data["Province"].dropna().unique()
        )

        selected_province = st.selectbox(
            "Select a province",
            provinces
        )

        province_data = year_data[
            year_data["Province"] == selected_province
        ]

        st.subheader(
            f"{selected_province} — {selected_year}"
        )

        partner_summary = (
            province_data.groupby("Trading Partner")[
                "Value Billions CAD"
            ]
            .sum()
            .sort_values(ascending=False)
        )

        st.bar_chart(partner_summary)

        st.subheader("Trade data")

        st.dataframe(
            province_data[
                [
                    "Trading Partner",
                    "Product Section",
                    "Value Billions CAD"
                ]
            ],
            use_container_width=True,
            hide_index=True
        )

        csv = province_data.to_csv(index=False).encode("utf-8")

        st.download_button(
            "Download trade statistics (CSV)",
            csv,
            "canada_trade_statistics.csv",
            "text/csv"
        )

        st.markdown(
            f"[Open Statistics Canada Table 12-10-0173-01]({STATCAN_TRADE_URL})"
        )

    except Exception as error:

        st.error(
            "Statistics Canada trade data could not be loaded."
        )

        st.code(str(error))

        st.markdown(
            f"[Open the Statistics Canada trade table]({STATCAN_TRADE_URL})"
        )


# ============================================================
# PROVINCIAL IMPACT
# ============================================================

elif page == "Provincial Impact":

    st.title("Provincial Impact")

    st.write(
        "Explore how much each province trades with the United States "
        "and how many exporting establishments sell to the U.S."
    )

    st.info(
        "These indicators describe trade exposure. They are NOT "
        "a direct estimate of tariff damages, lost jobs or "
        "economic losses."
    )

    province_list = EXPORTER_2025["Province"].tolist()

    selected_province = st.selectbox(
        "Choose a province",
        province_list
    )

    exporter_row = EXPORTER_2025[
        EXPORTER_2025["Province"] == selected_province
    ].iloc[0]

    st.subheader(selected_province)

    c1, c2, c3 = st.columns(3)

    c1.metric(
        "Exporters selling to the U.S. (2025)",
        f'{int(exporter_row["Exporters to U.S."]):,}'
    )

    c2.metric(
        "Total exporting establishments (2025)",
        f'{int(exporter_row["All Exporters"]):,}'
    )

    c3.metric(
        "Share selling to the U.S.",
        f'{exporter_row["U.S. Exporter Share (%)"]:.1f}%'
    )

    st.caption(
        "Exporter-establishment counts are not export dollar values. "
        "They count establishments that sold to the United States."
    )

    st.divider()

    st.subheader("Provincial merchandise exports")

    try:

        trade = load_provincial_trade()

        available_years = sorted(
            trade["Year"].dropna().astype(int).unique(),
            reverse=True
        )

        selected_year = st.selectbox(
            "Select trade year",
            available_years,
            key="provincial_year"
        )

        year_data = trade[
            trade["Year"] == selected_year
        ].copy()

        province_data = year_data[
            year_data["Province"].astype(str).str.contains(
                selected_province,
                case=False,
                na=False
            )
        ]

        us_data = province_data[
            province_data["Trading Partner"].astype(str).str.contains(
                "United States",
                case=False,
                na=False
            )
        ]

        total_data = province_data[
            province_data["Trading Partner"].astype(str).str.contains(
                "all countries|world",
                case=False,
                na=False,
                regex=True
            )
        ]

        us_total = us_data["Value Billions CAD"].sum()

        all_total = total_data["Value Billions CAD"].sum()

        if all_total == 0:

            st.warning(
                "A total for all trading partners was not identified "
                "in this data selection."
            )

        else:

            share = (us_total / all_total) * 100

            c1, c2, c3 = st.columns(3)

            c1.metric(
                "Exports to the U.S.",
                money_billions(us_total)
            )

            c2.metric(
                "Exports to all countries",
                money_billions(all_total)
            )

            c3.metric(
                "U.S. share of exports",
                f"{share:.1f}%"
            )

        st.caption(
            "Statistics Canada table values are expressed in "
            "thousands of Canadian dollars. This page converts "
            "them to billions of Canadian dollars."
        )

        st.divider()

        st.subheader("Compare provinces")

        comparison = (
            year_data[
                year_data["Trading Partner"].astype(str).str.contains(
                    "United States",
                    case=False,
                    na=False
                )
            ]
            .groupby("Province")["Value Billions CAD"]
            .sum()
            .sort_values(ascending=False)
        )

        st.bar_chart(comparison)

        st.divider()

        st.subheader(
            f"Exports to the U.S. by product section — {selected_province}"
        )

        if not us_data.empty:

            product_summary = (
                us_data.groupby("Product Section")[
                    "Value Billions CAD"
                ]
                .sum()
                .sort_values(ascending=False)
            )

            st.bar_chart(product_summary)

            st.dataframe(
                product_summary.reset_index(),
                use_container_width=True,
                hide_index=True
            )

        else:

            st.warning(
                "No U.S. export records were found for this selection."
            )

        csv = province_data.to_csv(index=False).encode("utf-8")

        st.download_button(
            "Download provincial trade data (CSV)",
            csv,
            "provincial_trade_data.csv",
            "text/csv"
        )

    except Exception as error:

        st.error(
            "The provincial merchandise trade data could not be loaded."
        )

        st.code(str(error))

        st.write(
            "The 2025 exporter-establishment indicators above "
            "are separate from the merchandise trade-value dataset."
        )

    st.divider()

    st.subheader("Data sources")

    st.markdown(
        f"[Statistics Canada — Provincial exports and trading partners]({STATCAN_TRADE_URL})"
    )

    st.markdown(
        f"[Statistics Canada — Exporting establishments]({STATCAN_EXPORTERS_URL})"
    )

    st.markdown(
        f"[Statistics Canada — Monthly provincial trade data]({STATCAN_MONTHLY_URL})"
    )


# ============================================================
# SOURCES
# ============================================================

elif page == "Sources":

    st.title("Sources and Methodology")

    st.write(
        "TradeWatch Canada uses government and research sources "
        "to help users explore Canadian and U.S. trade measures."
    )

    st.subheader("Government of Canada")

    st.markdown(
        f"[Canadian counter-tariff list]({CANADA_TARIFF_URL})"
    )

    st.markdown(
        f"[Government of Canada — U.S. tariff questions and answers]({GOVERNMENT_FAQ_URL})"
    )

    st.markdown(
        f"[Government of Canada — Supporting exporters]({GOVERNMENT_SUPPORT_URL})"
    )

    st.subheader("Statistics Canada")

    st.markdown(
        f"[Table 12-10-0173-01 — Merchandise trade by province and country]({STATCAN_TRADE_URL})"
    )

    st.markdown(
        f"[Exporting establishments by province]({STATCAN_EXPORTERS_URL})"
    )

    st.markdown(
        f"[Table 12-10-0099-01 — Monthly provincial trade]({STATCAN_MONTHLY_URL})"
    )

    st.markdown(
        f"[Statistics Canada Web Data Service guide]({STATCAN_API_GUIDE})"
    )

    st.subheader("Other research sources")

    st.markdown(
        f"[CFIB — U.S. tariffs]({CFIB_URL})"
    )

    st.markdown(
        "[Global News — Reporting on Canadian trade and tariffs]"
        "(https://globalnews.ca/news/12173347/carney-338-tariffs/)"
    )

    st.divider()

    st.subheader("Methodology and limitations")

    st.markdown("""
    - Canadian counter-tariffs and U.S. tariffs are presented separately.
    - The Canadian tariff tracker uses the Government of Canada's published list.
    - The U.S. tariff tracker uses CFIB information and should be checked against official U.S. sources.
    - Industry classifications are approximate groupings based on product codes.
    - Provincial exporter-establishment counts measure businesses that sell to the U.S.; they are not dollar values.
    - Provincial trade values are merchandise trade statistics, not estimates of tariff-related losses.
    - Export statistics can be affected by product classification, province of origin and revisions.
    - Exact customs treatment depends on the complete product classification, country-of-origin rules and applicable exemptions.
    """)

    st.caption(
        "TradeWatch Canada is an independent information project. "
        "It is not a government website and does not provide "
        "customs or legal advice."
    )


# ============================================================
# TRADEWATCH CANADA — AUTHOR FOOTER
# ============================================================

st.divider()

st.markdown("""
<div style="
    text-align: center;
    padding: 25px 10px;
    color: #cbd5e1;
">

    <h2 style="color: #ffffff;">
        🍁 TradeWatch Canada
    </h2>

    <p style="font-size: 16px;">
        An independent Canada–United States trade information project.
    </p>

    <p style="font-size: 15px;">
        Created and developed by <strong>Mahir Khimji</strong>
    </p>

    <p style="font-size: 12px; color: #94a3b8;">
        Research • Trade Statistics • Tariff Information
    </p>

    <p style="font-size: 12px; color: #94a3b8;">
        © 2026 Mahir Khimji. All rights reserved.
    </p>

    <p style="font-size: 11px; color: #64748b;">
        TradeWatch Canada is an independent project and is not
        affiliated with the Government of Canada or the U.S. government.
    </p>

</div>
""", unsafe_allow_html=True)
