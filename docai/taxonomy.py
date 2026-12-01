# Weights reward specific product phrases over generic office or chapter terms.
PRODUCT_RULES = {
    "Food": (
        r"\b(?:food (?:safety|processing|products?|facility|manufacturer)|human food|"
        r"seafood|juice haccp|fresh produce|ready.to.eat|infant formula)\b",
    ),
    "Dietary supplements": (r"\bdietary supplements?\b", r"\bsupplement facts\b"),
    "Drugs": (
        r"\b(?:finished pharmaceuticals?|drug products?|pharmaceuticals?|"
        r"(?:unapproved|prescription|compounded|over.the.counter|new|otc) drugs?|"
        r"active pharmaceutical ingredients?|pharmaceutical compounding)\b",
    ),
    "Medical devices": (
        r"\b(?:medical devices?|device (?:quality system|classification|listing)|"
        r"premarket notification|510\s*\(\s*k\s*\)|in vitro diagnostic|"
        r"investigational device exemptions?|(?:kits?|products?) (?:are|is) (?:an? )?devices?)\b",
    ),
    "Cosmetics": (r"\b(?:cosmetics?(?!\s+act\b)|personal care products?)\b",),
    "Tobacco": (
        r"\b(?:tobacco products?|cigarettes?|e.cigarettes?|"
        r"electronic nicotine delivery systems?|premarket tobacco|nicotine pouches|vape)\b",
    ),
    "Veterinary products": (
        r"\b(?:new animal drugs?|animal drugs?|veterinary (?:products?|drugs?|medicine)|"
        r"animal food|pet food|medicated feed)\b",
    ),
    "Biologics": (
        r"\b(?:biologics?|biological products?|stem cells?|stem cell products?|"
        r"human cells, tissues|exosome products?|blood products?|vaccines?)\b",
    ),
}

CATEGORY_CFR = {
    "Food": {"1", "101", "112", "113", "114", "117", "120", "123"},
    "Dietary supplements": {"111", "190"},
    "Drugs": {"201", "207", "210", "211", "310", "314"},
    "Medical devices": {"801", "803", "806", "807", "812", "814", "820", "830"},
    "Tobacco": {"1100", "1120", "1140", "1143", "1150"},
    "Veterinary products": {"225", "226", "500", "501", "507", "514", "558"},
    "Biologics": {"600", "601", "606", "610", "630", "1271"},
}

OFFICE_RULES = {
    "Drugs": r"\b(?:CDER|drug evaluation)\b",
    "Medical devices": r"\b(?:CDRH|radiological health)\b",
    "Tobacco": r"\b(?:CTP|center for tobacco)\b",
    "Veterinary products": r"\b(?:CVM|veterinary medicine)\b",
    "Biologics": r"\b(?:CBER|biologics evaluation)\b",
}

TOPIC_RULES = {
    "Manufacturing practices": (
        r"\bcgmp\b|\bcurrent good manufacturing practic|\bquality system regulation\b|"
        r"\bquality control unit\b|\bproduction and process controls?\b"
    ),
    "Unapproved product": (
        r"\bunapproved (?:new |animal |biological |medical )*(?:drugs?|products?|devices?)\b|"
        r"\b(?:no|without an?|without|lack(?:ing|s)?) (?:FDA )?(?:premarket |marketing )?(?:approval|clearance|authorization)\b|"
        r"\bno (?:approved (?:new drug application|application)|approved biologics license)\b"
    ),
    "Misbranding or labeling": (
        r"\bmisbrand(?:ed|ing)\b|\badequate directions for use\b|"
        r"\blabel(?:s|ing|ling)? (?:is |are )?(?:false|misleading|incomplete)\b|"
        r"\bfail(?:ed|ure) to (?:declare|identify) (?:an? |the )?(?:ingredients?|allergens?)\b"
    ),
    "Unauthorized marketing": (
        r"\b(?:false or misleading (?:promotional|advertis)|misleading (?:claims|promotion)|"
        r"unlawful(?:ly)? promot|illegally promot|unauthorized claims|advertising violations?)"
    ),
    "Food safety controls": (
        r"\b(?:food safety plan|hazard analysis|haccp|preventive controls?|"
        r"sanitation controls?|environmental monitoring|pest control|"
        r"unsanitary conditions?|insanitary conditions?)\b"
    ),
    "Recordkeeping": (
        r"\bfail(?:ed|ure) to (?:[a-z]+ ){0,3}(?:maintain|retain|establish|keep|document|record)"
        r" (?:[a-z]+ ){0,5}(?:records?|documentation|logs?)\b|"
        r"\b(?:did|do|does) not (?:establish and )?(?:keep|retain|maintain|prepare)"
        r" (?:[a-z]+ ){0,5}(?:records?|documentation|logs?)\b|"
        r"\bfail(?:ed|ure) to prepare (?:(?:batch|production|control|master|manufacturing|and) )*records?\b|"
        r"\brecordkeeping (?:violations?|deficienc\w+|requirements?)\b|"
        r"\bincomplete (?:(?:manufacturing|production|laboratory|batch) )?(?:records?|documentation)\b"
    ),
    "Reporting or registration": (
        r"\b(?:fail(?:ed|ure) to (?:submit|report|register|list)|"
        r"adverse event reporting|medical device reporting|"
        r"registration and listing requirements|unregistered establishments?)\b|"
        r"\b(?:(?:did|do|does) not submit|(?:has|have) not submitted) "
        r"(?:any )?(?:adverse event reports?|(?:a |the )?report of correction or removal|"
        r"an update to (?:(?:your|the) )?(?:facility['’]s )?registration|to GUDID)\b"
    ),
    "Adulteration": (r"\badulterat(?:e[ds]?|ion)\b"),
    "Import controls": (
        r"\b(?:foreign supplier verification program|fsvp|"
        r"fail(?:ed|ure) to (?:[a-z]+ ){0,4}(?:verify|evaluate) (?:[a-z]+ ){0,2}foreign supplier)\b"
    ),
    "Clinical investigation": (
        r"\b(?:clinical investigators?|clinical investigations?|informed consent|"
        r"institutional review board|investigational plan|protocol deviations?)\b"
    ),
    "Product safety": (
        r"\b(?:serious adverse (?:events?|reactions?)|products? (?:was|were|is|are) contaminated|"
        r"contaminated with|products? (?:pose|poses) (?:a )?(?:serious |significant )?risk|"
        r"unsafe (?:ingredients?|food additives?))\b"
    ),
}

CATEGORIES = (*PRODUCT_RULES, "Other / unclear")
TOPICS = (*TOPIC_RULES, "Other")
