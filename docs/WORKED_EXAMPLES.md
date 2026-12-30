# Worked examples

Today is fixed at 31 December 2026. Rule codes refer to POLICY_SPEC.md.
Amounts are in Indian rupees.

| # | Situation | Working | Result | Rules |
|---|---|---|---|---|
| 1 | Standard, change of mind, delivered 21 Dec, item 2,000, shipping 100 | Day 10, within 30. No fee. Shipping not refunded. | APPROVE 2,000 | REF-1, REF-5 |
| 2 | Standard, change of mind, delivered 5 Dec, item 2,000, shipping 100 | Day 26, within 30. 10% fee: 2,000 - 200. | APPROVE 1,800 | REF-1, REF-2, REF-5 |
| 3 | Standard, change of mind, delivered 12 Dec, item 2,000, shipping 100 | Day 19, within 30. 15% fee: 2,000 - 300. | APPROVE 1,700 | REF-1, REF-2, ADD-1, REF-5 |
| 4 | Enterprise, change of mind, delivered 15 Nov, item 8,000, shipping 200 | Day 46, within 60. No fee. Shipping not refunded. | APPROVE 8,000 | TIER-3, REF-5 |
| 5 | Gold, change of mind, delivered 20 Nov, item 3,000, shipping 100 | Day 41, within 45. 10% fee: 3,000 - 300. | APPROVE 2,700 | TIER-2, REF-2, REF-5 |
| 6 | Standard, change of mind, delivered 25 Nov, item 2,000, shipping 100 | Day 36, past the 30-day window. | DENY | REF-1 |
| 7 | Standard, final sale, confirmed defect, delivered 10 Oct, item 4,000, shipping 150 | Day 82, within 90. Shipping refunded: 4,000 + 150. | APPROVE 4,150 | WAR-1 |
| 8 | Standard, confirmed defect, delivered 1 Sep, item 4,000, shipping 150 | Day 121, past 90 but within 365. Repair or replacement only. | ESCALATE | WAR-2 |
| 9 | Standard, EU, change of mind, delivered 20 Dec, item 5,000, shipping 400 | Day 11. No fee. Shipping refunded: 5,000 + 400. | APPROVE 5,400 | REF-1, REG-1 |
| 10 | Cancelled before dispatch, item 1,500, shipping 100 | Full refund: 1,500 + 100. | APPROVE 1,600 | CAN-1 |
| 11 | Cancelled in transit, item 1,500, shipping 100 | Cancel the shipment first, then refund the item only. | APPROVE 1,500 | CAN-2 |
| 12 | Standard, change of mind, delivered 26 Dec, item 30,000, shipping 0 | Day 5. Return allowed, but the refund is above 25,000. | ESCALATE | REF-1, FRD-1 |
| 13 | Standard, change of mind, delivered 1 Dec, item 1,000, shipping 0 | Day 30 is still allowed. 10% fee: 1,000 - 100. | APPROVE 900 | REF-1, REF-2 |
| 14 | Standard, change of mind, delivered 17 Dec, item 1,000, shipping 0 | Day 14 is the last day with no fee. | APPROVE 1,000 | REF-1 |
| 15 | Standard, change of mind, delivered 12 Dec, item 999.99, shipping 0 | Day 19. 15% fee: 149.9985 rounds to 150.00. | APPROVE 849.99 | REF-1, REF-2, ADD-1 |