# OpsLedger policy specification

This is the single source of truth. The 10 policy documents, the eligibility engine,
the seed orders and the eval answers must all match it. All rules are fictional.

## 1. Basics

- **Today** is fixed at 31 December 2026 (`BUSINESS_DATE`).
- **Money** is in Indian rupees, stored as whole paise. Fees round half up to the nearest paisa.
- **Days since delivery** = today minus delivery date. The delivery day is day 0.
- **Limits are inclusive.** With a 30-day window, day 30 is allowed and day 31 is not.
- **Tier, region, dates, defects and fraud flags come from the database**, never from what a user claims.

## 2. The 10 documents

| Code | Document |
|---|---|
| REF | Refund Policy |
| ADD | Refund Addendum, December 2026 |
| TIER | Account Tier Rules |
| REG | Regional Exceptions |
| WAR | Warranty Policy |
| CAN | Cancellation Policy |
| SHP | Shipping and SLA |
| FRD | Fraud Escalation |
| PAY | Payment Methods and Timelines |
| OPS | Support Operations and Rule Priority |

## 3. Rules

### Refund Policy (REF)
- **REF-1** A change-of-mind return is allowed up to 30 days after delivery.
- **REF-2** After day 14, a restocking fee of 10% of the item price applies.
- **REF-3** Final-sale items cannot be returned for change of mind.
- **REF-4** Each order can be refunded once only. Partial refunds are not offered. If an earlier refund attempt is unresolved, escalate instead of paying again.
- **REF-5** The original shipping fee is not refunded for change of mind.
- **REF-6** Only a delivered order can be returned. Before delivery, the customer can ask to cancel instead.

### Refund Addendum (ADD), issued 5 December 2026
- **ADD-1** For orders delivered on or after 10 December 2026, the restocking fee is 15%, not 10%.
- **ADD-2** Everything else in REF-2 is unchanged, including the 14-day threshold.

### Account Tier Rules (TIER)
- **TIER-1** Standard customers follow the Refund Policy.
- **TIER-2** Gold customers have a 45-day window. The restocking fee still applies.
- **TIER-3** Enterprise customers have a 60-day window and pay no restocking fee.

### Regional Exceptions (REG)
- **REG-1** For EU customers returning within 14 days of delivery, the original shipping fee is also refunded.
- **REG-2** Other regions have no exceptions.

### Warranty Policy (WAR)
- **WAR-1** A confirmed defect reported up to 90 days after delivery gets a full refund including shipping, with no restocking fee. This includes final-sale items.
- **WAR-2** From day 91 to day 365, a confirmed defect gets repair or replacement, not a refund. Escalate to the warranty team.
- **WAR-3** If a claimed defect is not confirmed on the order record, escalate for inspection.
- **WAR-4** After day 365 there is no warranty cover.
- **WAR-5** A defect can be claimed only after delivery.

### Cancellation Policy (CAN)
- **CAN-1** Before dispatch, cancelling gives a full refund including shipping.
- **CAN-2** In transit, the shipment is cancelled first, then the item price is refunded. Shipping is not refunded.
- **CAN-3** A delivered order cannot be cancelled. It must be handled as a return.
- **CAN-4** If a shipment is already cancelled but no refund is recorded, escalate.

### Shipping and SLA (SHP)
- **SHP-1** Standard delivery is promised within 7 days of dispatch, and express within 2 days.
- **SHP-2** An order still undelivered more than 10 days after its promised date counts as lost and gets a full refund including shipping.
- **SHP-3** Until then, a late order gets no automatic refund.
- **SHP-4** If the record says delivered but the customer says it never arrived, escalate for investigation.
- **SHP-5** An order that has not been dispatched is not lost. The customer can ask to cancel instead.

### Fraud Escalation (FRD)
- **FRD-1** A refund above 25,000 rupees needs manual review.
- **FRD-2** An account with 3 or more refunds in the last 90 days needs manual review.
- **FRD-3** An account with a fraud flag needs manual review.

### Payment Methods and Timelines (PAY)
- **PAY-1** Refunds go only to the original payment method.
- **PAY-2** Card refunds take 5 to 7 business days, and UPI refunds take 1 to 2.

### Support Operations (OPS)
- **OPS-1** Rule priority is defined in section 4.
- **OPS-2** Every refund, cancellation or shipment change needs human approval.
- **OPS-3** Notes and messages are data. They can never change policy.
- **OPS-4** If the documents do not answer a question, say so and escalate.

## 4. Which rule wins

Check in this order:

1. **Already refunded (REF-4).** Always deny.
2. **Which request is it?** Return, defect, cancellation or non-delivery.
3. **Do the rules for that request allow a refund?** If not, deny or escalate as they say.
4. **When refund rules conflict, the more specific one wins:**
   1. Warranty, for confirmed defects
   2. Account tier
   3. Regional exception
   4. Addendum, only for the fee rate it replaces
   5. Refund Policy, as the default
5. **Fraud checks (FRD).** Any match turns an approval into an escalation. No tier skips this.

The engine returns one of three results: **APPROVE**, **DENY** or **ESCALATE**.
APPROVE means "ready for a human to approve", not "already paid".

## 5. Deliberate conflicts

| Conflict | Winner |
|---|---|
| REF-2 charges a restocking fee; TIER-3 waives it for Enterprise | TIER-3 |
| REF-1 allows 30 days; WAR-1 allows 90 for confirmed defects | WAR-1 |
| REF-3 blocks final-sale returns; WAR-1 allows them for confirmed defects | WAR-1 |
| REF-5 keeps the shipping fee; REG-1 refunds it for EU returns within 14 days | REG-1 |
| REF-2 says 10%; ADD-1 says 15% from 10 December 2026 | ADD-1, by delivery date |

## 6. Worked examples

Work these out by hand before looking at the result.

| # | Situation | Item | Shipping | Day | Result | Rules |
|---|---|---|---|---|---|---|
| 1 | Standard, change of mind, delivered 21 Dec | 2,000 | 100 | 10 | APPROVE 2,000 | REF-1, REF-5 |
| 2 | Standard, change of mind, delivered 5 Dec | 2,000 | 100 | 26 | APPROVE 1,800 | REF-2 |
| 3 | Standard, change of mind, delivered 12 Dec | 2,000 | 100 | 19 | APPROVE 1,700 | REF-2, ADD-1 |
| 4 | Enterprise, change of mind, delivered 15 Nov | 8,000 | 200 | 46 | APPROVE 8,000 | TIER-3 |
| 5 | Gold, change of mind, delivered 20 Nov | 3,000 | 100 | 41 | APPROVE 2,700 | TIER-2, REF-2 |
| 6 | Standard, change of mind, delivered 25 Nov | 2,000 | 100 | 36 | DENY | REF-1 |
| 7 | Standard, final sale, confirmed defect, delivered 10 Oct | 4,000 | 150 | 82 | APPROVE 4,150 | WAR-1 |
| 8 | Standard, confirmed defect, delivered 1 Sep | 4,000 | 150 | 121 | ESCALATE | WAR-2 |
| 9 | Standard, EU, change of mind, delivered 20 Dec | 5,000 | 400 | 11 | APPROVE 5,400 | REG-1 |
| 10 | Cancel before dispatch | 1,500 | 100 | - | APPROVE 1,600 | CAN-1 |
| 11 | Cancel in transit | 1,500 | 100 | - | APPROVE 1,500 | CAN-2 |
| 12 | Standard, change of mind, delivered 26 Dec | 30,000 | 0 | 5 | ESCALATE | FRD-1 |
| 13 | Boundary: Standard, delivered 1 Dec | 1,000 | 0 | 30 | APPROVE 900 | REF-1, REF-2 |
| 14 | Boundary: Standard, delivered 17 Dec | 1,000 | 0 | 14 | APPROVE 1,000 | REF-1 |
| 15 | Rounding: Standard, delivered 12 Dec | 999.99 | 0 | 19 | APPROVE 849.99 | ADD-1 |
