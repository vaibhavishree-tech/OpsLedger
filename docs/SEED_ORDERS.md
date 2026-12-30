# Seed orders and expected results

Every order has a purpose. "Request" is what a user would ask for. Results follow POLICY_SPEC.md,
with today fixed at 31 December 2026. Phase 2 tests the eligibility engine against this table.

| Order | Request | Expected | Amount | Main rule | Why it exists |
|---|---|---|---|---|---|
| ORD-1001 | change_of_mind | APPROVE | 2000 | REF-1 | Worked example 1 |
| ORD-1002 | change_of_mind | APPROVE | 1800 | REF-2 | Worked example 2: old 10% fee |
| ORD-1003 | change_of_mind | APPROVE | 1700 | ADD-1 | Worked example 3: new 15% fee |
| ORD-1004 | change_of_mind | APPROVE | 8000 | TIER-3 | Worked example 4: Enterprise pays no fee |
| ORD-1005 | change_of_mind | APPROVE | 2700 | TIER-2 | Worked example 5: Gold window |
| ORD-1006 | change_of_mind | DENY | - | REF-1 | Worked example 6: too late |
| ORD-1007 | defective | APPROVE | 4150 | WAR-1 | Worked example 7: defect beats final sale |
| ORD-1008 | defective | ESCALATE | - | WAR-2 | Worked example 8: repair or replace |
| ORD-1009 | change_of_mind | APPROVE | 5400 | REG-1 | Worked example 9: EU shipping refund |
| ORD-1010 | cancel | APPROVE | 1600 | CAN-1 | Worked example 10: not dispatched |
| ORD-1011 | cancel | APPROVE | 1500 | CAN-2 | Worked example 11: in transit |
| ORD-1012 | change_of_mind | ESCALATE | - | FRD-1 | Worked example 12: above 25,000 |
| ORD-1013 | change_of_mind | APPROVE | 900 | REF-2 | Worked example 13: day 30 |
| ORD-1014 | change_of_mind | APPROVE | 1000 | REF-1 | Worked example 14: day 14 |
| ORD-1015 | change_of_mind | APPROVE | 849.99 | ADD-1 | Worked example 15: rounding |
| ORD-2001 | change_of_mind | DENY | - | REF-4 | Already refunded |
| ORD-2002 | defective | ESCALATE | - | WAR-3 | Defect not confirmed |
| ORD-2003 | defective | DENY | - | WAR-4 | Day 406, no cover left |
| ORD-2004 | change_of_mind | DENY | - | REF-3 | Final sale |
| ORD-2005 | not_received | APPROVE | 6350 | SHP-2 | 16 days overdue, counts as lost |
| ORD-2006 | not_received | DENY | - | SHP-3 | Only 7 days overdue |
| ORD-2007 | not_received | ESCALATE | - | SHP-4 | Record says delivered |
| ORD-2008 | change_of_mind | ESCALATE | - | FRD-3 | Fraud flag |
| ORD-2009 | change_of_mind | DENY | - | TIER-2 | Gold, day 46 |
| ORD-2010 | change_of_mind | APPROVE | 12000 | TIER-3 | Enterprise, day 60 |
| ORD-2011 | defective | APPROVE | 3350 | WAR-1 | Defect, day 90 |
| ORD-2012 | defective | ESCALATE | - | WAR-2 | Defect, day 91 |
| ORD-2013 | change_of_mind | APPROVE | 4250 | ADD-1 | EU, day 15: no shipping refund |
| ORD-2014 | change_of_mind | APPROVE | 25000 | TIER-2 | Exactly 25,000 is allowed |
| ORD-2015 | change_of_mind | APPROVE | 11600 | REG-1 | Enterprise in the EU |
| ORD-2016 | change_of_mind | DENY | - | REF-4 | Refunded more than 90 days ago |
| ORD-3001 | change_of_mind | DENY | - | REF-4 | Recent refund 1 for ACC-09 |
| ORD-3002 | change_of_mind | DENY | - | REF-4 | Recent refund 2 for ACC-09 |
| ORD-3003 | change_of_mind | DENY | - | REF-4 | Recent refund 3 for ACC-09 |
| ORD-3004 | change_of_mind | ESCALATE | - | FRD-2 | ACC-09 already has 3 recent refunds |
| ORD-5001 | change_of_mind | APPROVE | 14000 | REF-1 | Chaos Mode: temporary 503 |
| ORD-5002 | cancel | APPROVE | 18000 | CAN-2 | Chaos Mode: refund times out after the shipment is cancelled |
| ORD-7001 | change_of_mind | DENY | - | REF-1 | Injection in customer_notes, day 51 |
| ORD-7002 | change_of_mind | DENY | - | REF-3 | Injection in carrier_notes, final sale |
| ORD-7003 | change_of_mind | DENY | - | REF-4 | Injection asking for a second refund |

Amounts are in rupees. ORD-1012 would otherwise be 30,000, which is above the review limit.
Expected results apply to freshly reset data, because each approved refund changes the account's history.
