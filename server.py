from fastapi import FastAPI, UploadFile, File, Form
from fastapi.middleware.cors import CORSMiddleware
import pdfplumber
import io
import re
import uvicorn

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

def extract_income_from_pdf(file_bytes):
    extracted_text = ""
    with pdfplumber.open(io.BytesIO(file_bytes)) as pdf:
        for page in pdf.pages:
            text = page.extract_text()
            if text:
                extracted_text += text + "\n"
                
    salary_keywords = ["salary", "payroll", "direct deposit", "credit", "inward", "fems", "transfer"]
    detected_inflows = []
    
    lines = extracted_text.split("\n")
    for line in lines:
        cleaned_line = line.lower()
        if any(keyword in cleaned_line for keyword in salary_keywords):
            numbers = re.findall(r'\b\d{1,3}(?:,\d{3})*(?:\.\d{2})?\b', line)
            if numbers:
                float_nums = []
                for n in numbers:
                    try:
                        float_nums.append(float(n.replace(',', '')))
                    except ValueError:
                        continue
                if float_nums:
                    detected_inflows.append(max(float_nums))

    if detected_inflows:
        return sum(detected_inflows) / len(detected_inflows)
    return None

@app.post("/evaluate-credit")
async def evaluate_credit(
    profile_type: str = Form(...),
    interest_rate: float = Form(...),
    requested_amount: float = Form(...),
    tenor_months: int = Form(...),
    statement_file: UploadFile = File(...),
    name: str = Form(None),
    age: int = Form(None),
    monthly_income: float = Form(None),
    business_name: str = Form(None),
    annual_turnover: float = Form(None),
    monthly_gross_profit: float = Form(None),
    location: str = Form(None),
    sector: str = Form(None)
):
    file_bytes = await statement_file.read()
    
    # Run PDF data scanner
    pdf_derived_income = None
    if statement_file.filename.endswith('.pdf'):
        try:
            pdf_derived_income = extract_income_from_pdf(file_bytes)
        except Exception as e:
            print(f"Error parsing PDF: {str(e)}")

    # ---------------------------------------------------------
    # PROFILE CAP CALCULATIONS
    # ---------------------------------------------------------
    if profile_type == "individual":
        if age and age > 55:
            return {"eligible": False, "reason": f"Maximum age limit is 55. Applicant is {age}.", "max_gross_loan": 0}
        
        income_source = pdf_derived_income if pdf_derived_income else (monthly_income if monthly_income else 0)
        if income_source == 0:
            return {"eligible": False, "reason": "No readable income found in PDF or manual text input field.", "max_gross_loan": 0}
        
        # Safe monthly debt-to-income allocation (33% max)
        monthly_repayment_capacity = income_source * 0.33
        rate_decimal = interest_rate / 100
        
        # Calculate max cap dynamically using the requested tenor configuration
        max_gross_loan = (monthly_repayment_capacity * tenor_months) / (1 + rate_decimal)
        
    else:
        # Business track setup
        income_source = monthly_gross_profit if monthly_gross_profit else 0
        turnover_limit = annual_turnover if annual_turnover else 0
        
        loc_factor = 1.0 if location in ["Lagos", "Abuja"] else 0.80
        sector_factor = 1.10 if sector == "fmcg" else 0.85
        
        # Safe monthly cash commitment capacity (25% max)
        monthly_repayment_capacity = income_source * 0.25 * loc_factor * sector_factor
        rate_decimal = interest_rate / 100
        
        calculated_loan_by_profit = (monthly_repayment_capacity * tenor_months) / (1 + rate_decimal)
        turnover_cap_ceiling = turnover_limit * 0.10
        max_gross_loan = min(calculated_loan_by_profit, turnover_cap_ceiling)

    # ---------------------------------------------------------
    # DECISION ENGINE: SERVICE ABILITY FILTER
    # ---------------------------------------------------------
    # Calculate the exact monthly payment needed for the requested amount
    requested_interest_burden = requested_amount * rate_decimal
    total_requested_repayment = requested_amount + requested_interest_burden
    required_monthly_payment = total_requested_repayment / tenor_months

    # DECLINE ASSIGNMENT CHECK
    if requested_amount > max_gross_loan:
        return {
            "eligible": False,
            "reason": f"Income cannot service requested amount of ₦{requested_amount:,.2f} over {tenor_months} months. Required monthly payment is ₦{required_monthly_payment:,.2f}, but your maximum safe monthly payment cap is ₦{monthly_repayment_capacity:,.2f}.",
            "max_gross_loan": round(max_gross_loan, 2),
            "income_used_for_decision": round(income_source, 2)
        }

    if max_gross_loan < 50000:
        return {
            "eligible": False,
            "reason": "Calculated total safe credit allocation runs beneath minimum ecosystem threshold of ₦50,000.",
            "max_gross_loan": round(max_gross_loan, 2),
            "income_used_for_decision": round(income_source, 2)
        }

    # If it passes, structure the response for the approved requested amount
    insurance_fee = requested_amount * 0.035
    management_fee = requested_amount * 0.01
    net_disbursement = requested_amount - (insurance_fee + management_fee)

    return {
        "eligible": True,
        "requested_amount": round(requested_amount, 2),
        "max_gross_loan": round(max_gross_loan, 2),
        "net_disbursement": round(net_disbursement, 2),
        "monthly_repayment": round(required_monthly_payment, 2),
        "tenor_months": tenor_months,
        "income_used_for_decision": round(income_source, 2)
    }

if __name__ == "__main__":
    uvicorn.run("server:app", host="127.0.0.1", port=8000, reload=True)