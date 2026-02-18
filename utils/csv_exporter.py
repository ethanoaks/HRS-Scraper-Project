"""
utils/csv_exporter.py - Exports scraped property data to CSV files.

WHAT IS CSV?
CSV stands for "Comma-Separated Values." It's the simplest way to store
tabular data (rows and columns) as plain text. Each line is a row, and
values within each row are separated by commas.

Example CSV:
    case_number,address,owner,amount
    2024-CA-001234,123 Main St,John Smith,250000
    2024-CA-005678,456 Oak Ave,Jane Doe,180000

WHY CSV?
- Universally supported (Excel, Google Sheets, databases all read CSV)
- Human-readable (you can open it in Notepad)
- Easy to import into CRM systems, mail merge tools, etc.
- No special software required

PYTHON CONCEPTS COVERED:
- The csv module (built into Python - no pip install needed)
- The pandas library for more advanced data handling
- File I/O: opening, writing, and closing files
- Context managers: the 'with' statement
- f-strings: formatted string literals
"""

import csv      # Python's built-in CSV reading/writing module
import os       # For file path operations
import logging
from datetime import datetime

import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import CSV_COLUMNS, OUTPUT_DIR

logger = logging.getLogger(__name__)


def export_to_csv(properties, filename=None):
    """
    Exports a list of property dictionaries to a CSV file.

    WHAT'S HAPPENING:
    1. We generate a filename with today's date (so files don't overwrite)
    2. We open the file for writing
    3. We write the column headers as the first row
    4. We write each property as a row

    CONTEXT MANAGERS (the 'with' statement):
    'with open(path, "w") as f:' does three things:
    1. Opens the file
    2. Gives us the file object as 'f'
    3. AUTOMATICALLY closes the file when the block ends
    This is safer than manually calling f.close() because it closes
    even if an error occurs inside the block.

    Args:
        properties: list[dict] - The property data to export.
                    Each dict should have keys matching CSV_COLUMNS.
        filename: Optional custom filename. If None, we auto-generate one.

    Returns:
        str: The full path to the created CSV file
    """
    if not properties:
        logger.warning("No properties to export!")
        return ""

    # Create the output directory if it doesn't exist
    # os.makedirs with exist_ok=True won't error if the dir already exists
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # Generate filename with date for uniqueness
    if filename is None:
        date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"distressed_properties_{date_str}.csv"

    filepath = os.path.join(OUTPUT_DIR, filename)

    # === Method 1: Using Python's built-in csv module ===
    # This is the "pure Python" way - no external dependencies needed.

    # 'w' = write mode (creates file or overwrites existing)
    # newline='' prevents extra blank lines on Windows
    # encoding='utf-8' handles special characters (accents, etc.)
    with open(filepath, "w", newline="", encoding="utf-8") as csvfile:

        # DictWriter takes a list of field names and writes dicts as rows.
        # It automatically maps dict keys to the correct columns.
        writer = csv.DictWriter(
            csvfile,
            fieldnames=CSV_COLUMNS,
            extrasaction="ignore",  # Silently skip dict keys not in fieldnames
        )

        # Write the header row (column names)
        writer.writeheader()

        # Write each property as a row
        for prop in properties:
            # Ensure all expected columns exist (fill missing with empty string)
            # dict comprehension: {key: value for key in iterable}
            row = {col: prop.get(col, "") for col in CSV_COLUMNS}
            writer.writerow(row)

    logger.info(f"Exported {len(properties)} properties to: {filepath}")
    return filepath


def export_with_pandas(properties, filename=None):
    """
    Alternative export using pandas - more powerful but requires the library.

    WHY PANDAS?
    The basic csv module works fine for simple exports, but pandas gives you:
    - Automatic data type detection
    - Easy sorting and filtering before export
    - Support for Excel (.xlsx), JSON, and other formats
    - Data cleaning tools (removing duplicates, handling missing values)

    Args:
        properties: list[dict] - The property data to export
        filename: Optional custom filename

    Returns:
        str: The full path to the created CSV file
    """
    try:
        import pandas as pd  # Import here so the module works even without pandas
    except ImportError:
        logger.warning("pandas not installed. Using basic CSV export instead.")
        return export_to_csv(properties, filename)

    if not properties:
        logger.warning("No properties to export!")
        return ""

    os.makedirs(OUTPUT_DIR, exist_ok=True)

    if filename is None:
        date_str = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"distressed_properties_{date_str}.csv"

    filepath = os.path.join(OUTPUT_DIR, filename)

    # Create a DataFrame - pandas' core data structure.
    # A DataFrame is like a spreadsheet: rows and columns with labels.
    df = pd.DataFrame(properties)

    # Ensure all expected columns exist, adding empty ones if missing
    for col in CSV_COLUMNS:
        if col not in df.columns:
            df[col] = ""

    # Reorder columns to match our CSV_COLUMNS order
    # This also drops any extra columns not in our schema
    df = df.reindex(columns=CSV_COLUMNS)

    # Remove exact duplicate rows
    # keep='first' means if there are duplicates, keep the first one
    original_count = len(df)
    df = df.drop_duplicates(subset=["case_number", "property_address"], keep="first")
    dupes_removed = original_count - len(df)
    if dupes_removed > 0:
        logger.info(f"Removed {dupes_removed} duplicate records")

    # Sort by sale_date so the most urgent leads are first
    # errors='coerce' means "if a date can't be parsed, make it NaT (Not a Time)"
    if "sale_date" in df.columns:
        df["_sort_date"] = pd.to_datetime(df["sale_date"], errors="coerce")
        df = df.sort_values("_sort_date", na_position="last")
        df = df.drop(columns=["_sort_date"])

    # Export to CSV
    # index=False prevents pandas from adding a row number column
    df.to_csv(filepath, index=False, encoding="utf-8")

    logger.info(f"Exported {len(df)} properties to: {filepath}")
    return filepath


def print_summary(properties):
    """
    Prints a nice summary of the scraped data to the console.

    This is useful for quickly seeing what we found without opening the CSV.

    Args:
        properties: list[dict] - The property data
    """
    if not properties:
        print("\nNo properties found.")
        return

    total = len(properties)
    with_phone = sum(1 for p in properties if p.get("phone_number"))
    with_email = sum(1 for p in properties if p.get("email"))
    with_address = sum(1 for p in properties if p.get("property_address"))
    with_amount = sum(1 for p in properties if p.get("amount_owed"))
    # "Contactable" = has at least a phone OR email
    contactable = sum(1 for p in properties if p.get("phone_number") or p.get("email"))

    print("\n" + "=" * 60)
    print("  SCRAPING RESULTS SUMMARY")
    print("=" * 60)
    print(f"  Total properties found:    {total}")
    print(f"  With addresses:            {with_address}")
    print(f"  With amounts owed:         {with_amount}")
    print(f"  With email addresses:      {with_email}")
    print(f"  With phone numbers:        {with_phone}")
    print(f"  Contactable (email/phone): {contactable}")
    if total > 0:
        print(f"  Contact hit rate:          {contactable/total*100:.1f}%")
    print("=" * 60)

    # Show the first 5 properties as a preview
    print("\n  PREVIEW (first 5 records):")
    print("-" * 60)

    for i, prop in enumerate(properties[:5], 1):
        print(f"\n  [{i}] Case: {prop.get('case_number', 'N/A')}")
        print(f"      Address: {prop.get('property_address', 'N/A')}")
        print(f"      Owner:   {prop.get('owner_name', 'N/A')}")
        print(f"      Email:   {prop.get('email', 'Not found')}")
        print(f"      Phone:   {prop.get('phone_number', 'Not found')}")
        print(f"      Amount:  ${prop.get('amount_owed', 'N/A')}")
        print(f"      Sale:    {prop.get('sale_date', 'N/A')}")

    if total > 5:
        print(f"\n  ... and {total - 5} more (see CSV file for all records)")
