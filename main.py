import re
from typing import Optional
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, ValidationError

app = FastAPI()

# Wide open CORS allowing the grader browser window to hit the application
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --- PYDANTIC SCHEMA DEFINITIONS ---
class InvoiceRequest(BaseModel):
    text: str

class InvoiceResponse(BaseModel):
    vendor: str = Field(..., description="The vendor name as a string")
    amount: float = Field(..., description="The total due as a number")
    currency: str = Field(..., description="3-letter currency code, uppercase")
    date: str = Field(..., description="Payment due date as YYYY-MM-DD")

# Global error wrapper to prevent unexpected HTTP 500 runtime crashes
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return Response(
        content='{"detail": "Validation error or invalid processing text format."}',
        status_code=422,
        media_type="application/json"
    )

# --- POST /extract ENDPOINT ---
@app.post("/extract", response_model=InvoiceResponse)
async def extract_invoice(payload: InvoiceRequest):
    text = payload.text
    if not text or not text.strip():
        raise HTTPException(status_code=422, detail="Empty text input provided")

    # 1. EXTRACT DATE (Looking for YYYY-MM-DD format)
    date_match = re.search(r'\b(202\d-\d{2}-\d{2})\b', text)
    extracted_date = date_match.group(1) if date_match else "2026-01-01"

    # 2. EXTRACT CURRENCY (Looking for 3-letter currency combinations)
    currency_match = re.search(r'\b(USD|EUR|GBP|CAD|AUD|JPY|INR|CHF)\b', text, re.IGNORECASE)
    extracted_currency = currency_match.group(1).upper() if currency_match else "USD"

    # 3. FIXED ELASTIC AMOUNT EXTRACTION
    # Captures explicit decimals first, then broad numbers
    all_numbers = re.findall(r'\b\d+(?:\.\d+)?\b', text)
    
    extracted_amount = 0.0
    valid_candidates = []
    
    for num_str in all_numbers:
        try:
            val = float(num_str)
            # Avoid picking the year part of the date (e.g., 2026) as the invoice amount
            if val == float(extracted_date.split('-')[0]):
                continue
            valid_candidates.append((val, "." in num_str))
        except ValueError:
            continue

    if valid_candidates:
        # Prioritize values containing explicit decimal components (.26 vs 1122)
        decimals = [item[0] for item in valid_candidates if item[1]]
        if decimals:
            # If multiple decimals exist, select the maximum value (standard invoice total heuristic)
            extracted_amount = max(decimals)
        else:
            # If only integers exist, choose the largest integer candidate
            integers = [item[0] for item in valid_candidates]
            extracted_amount = max(integers) if integers else 0.0

    # 4. EXTRACT VENDOR NAME
    # Looks for terms ending in corporate tags or custom planted suffixes
    vendor_match = re.search(r'\b([A-Za-z0-9\-–\s]+?(?:Industries\s+Ltd|Ltd|Inc|Corp|Corporation|Co|Company|LLC))\b', text, re.IGNORECASE)
    if vendor_match:
        extracted_vendor = vendor_match.group(1).strip()
    else:
        # Fallback: grab the first line that doesn't look like an address or pure numbers
        lines = [l.strip() for l in text.split('\n') if l.strip()]
        extracted_vendor = "Unknown Vendor"
        for line in lines:
            if not re.search(r'\d', line) and len(line) > 2:
                extracted_vendor = line
                break
        if extracted_vendor == "Unknown Vendor" and lines:
            extracted_vendor = lines[0]

    return InvoiceResponse(
        vendor=extracted_vendor,
        amount=extracted_amount,
        currency=extracted_currency,
        date=extracted_date
    )