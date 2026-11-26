import pandas as pd
from database import connect_database
from plot_regional_pps import GROUPS

pps = pd.read_csv("data/processed/gdp_pps_2000_2025.csv")
real = pd.read_csv("data/processed/nama_10_gdp_real_south_eu_2000_2025_20261119T155906271263Z.csv")

# Hämta  länderna bara en gång, ta bort dubletterna
countries = pps[["country_code", "country"]].drop_duplicates()

db = connect_database()
cursor = db.cursor()

# Importera geography
for index, row in countries.iterrows():
    country_code = row["country_code"]
    country_name = row["country"]

    for region in GROUPS:
        if country_code in GROUPS[region]:
            cursor.execute("""
                INSERT INTO geography
                (country_code, country_name, region, entity_type)
                VALUES (%s, %s, %s, %s)
            """, (country_code, country_name, region, "country"))

# Lägg till EU27 som jämförelse
cursor.execute("""
    INSERT INTO geography
    (country_code, country_name, region, entity_type)
    VALUES ('EU27_2020', 'European Union', NULL, 'aggregate')
""")

# Hämta statistiken rad för rad genom raditeratio
for index, row in pps.iterrows():
    country = row["country_code"]
    year = row["year"]
    pps_value = row["pps_index"]
    quality_flag = row["quality_flag"]

    if pd.isna(quality_flag):
        quality_flag = None

    cursor.execute("""
        INSERT INTO gdp_pps
        (country_code, year, pps_index, quality_flag)
        VALUES (%s, %s, %s, %s)
    """, (country, year, pps_value, quality_flag))

# Importera real BNP
for index, row in real.iterrows():
    country = row["country_code"]
    year = row["year"]
    gdp_index = row["real_gdp_index"]
    index_flag = row["real_gdp_index_flag"]
    growth = row["annual_real_gdp_growth"]
    growth_flag = row["annual_real_gdp_growth_flag"]

    if pd.isna(index_flag):
        index_flag = None

    if pd.isna(growth):
        growth = None

    if pd.isna(growth_flag):
        growth_flag = None

    cursor.execute("""
        INSERT INTO real_gdp
        (country_code, year, real_gdp_index,
         real_gdp_index_flag, annual_real_gdp_growth,
         annual_real_gdp_growth_flag)
        VALUES (%s, %s, %s, %s, %s, %s)
    """, (country, year, gdp_index, index_flag, growth, growth_flag))

db.commit()

cursor.close()
db.close()