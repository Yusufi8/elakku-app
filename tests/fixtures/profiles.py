"""Profiles from fields other than Odoo, for tests. Invented people, invented facts."""

NURSE = {
    "name": "Priya Raman", "current_designation": "Staff Nurse",
    "contact": {"email": "priya@example.com", "phone": "+91 90000 00001", "location": "Madurai, Tamil Nadu, India",
                "github": "", "linkedin": "linkedin.com/in/priya-example", "portfolio": ""},
    "locations": {"current_working": "Madurai, Tamil Nadu, India", "preferred": ["Madurai", "Bengaluru"]},
    "employment": [
        {"company": "Meenakshi Hospital", "title": "Staff Nurse", "start": "2023-06", "end": None, "location": "Madurai",
         "highlights": [{"text": "Cared for up to 6 ICU patients per shift, monitoring vital signs and giving medication.", "tags": []},
                        {"text": "Trained 4 new nurses on infection control and wound care routines.", "tags": []}]},
        {"company": "City Clinic", "title": "Nursing Intern", "start": "2022-06", "end": "2023-05", "location": "Madurai",
         "highlights": [{"text": "Assisted in the emergency ward and kept patient records in the clinic's EMR.", "tags": []}]},
    ],
    "education": [{"degree": "B.Sc Nursing", "institution": "Madurai Medical College", "years": "2018-2022"}],
    "projects": [], "certifications": ["BLS (American Heart Association)"],
    "skills": {"technical": ["Patient care", "ICU", "Vital signs", "Medication administration", "BLS", "Wound care", "EMR/EHR"],
               "functional": ["Infection control", "Clinical documentation"], "partial": ["ACLS"], "tools": []},
    "languages": ["Tamil", "English"], "exclusions": [], "review_flags": [],
    "application_facts": {"notice_period": "30 days", "authorized_to_work_in": ["India"]},
    "compensation": {"currency": "INR", "expected_india_min_annual": 360000, "current_ctc_answer": "I prefer to discuss this later."},
    "preferences": {"salary_min_inr_annual": 300000, "salary_target_inr_annual": 420000,
                    "target_roles": ["Staff Nurse", "ICU Nurse"]},
}

MARKETER = {
    "name": "Arjun Mehta", "current_designation": "Digital Marketing Executive",
    "contact": {"email": "arjun@example.com", "phone": "+91 90000 00002", "location": "Pune, India", "github": "",
                "linkedin": "", "portfolio": "arjun.example.com"},
    "locations": {"current_working": "Pune, India", "preferred": ["Pune", "Mumbai"]},
    "employment": [{"company": "GrowFast Media", "title": "Digital Marketing Executive", "start": "2022-01", "end": None,
                    "highlights": [{"text": "Ran Google Ads and Meta Ads campaigns for 5 retail clients.", "tags": []},
                                   {"text": "Wrote SEO blog posts and set up Google Analytics dashboards.", "tags": []}]}],
    "education": [{"degree": "BBA", "institution": "Pune University", "years": "2018-2021"}],
    "projects": [], "certifications": [],
    "skills": {"technical": ["SEO", "Google Ads", "Meta Ads", "Google Analytics", "Content writing"],
               "functional": ["Campaign management", "Market research"], "partial": ["HubSpot"], "tools": ["Canva", "WordPress"]},
    "languages": ["English", "Hindi", "Marathi"], "exclusions": [], "review_flags": [],
    "application_facts": {"notice_period": "Immediate joiner", "authorized_to_work_in": ["India"]},
    "compensation": {"currency": "INR", "expected_india_min_annual": 500000},
    "preferences": {"salary_min_inr_annual": 400000, "salary_target_inr_annual": 600000,
                    "target_roles": ["Digital Marketing Executive", "Performance Marketing Specialist"]},
}
