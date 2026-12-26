# Running a first pilot

A pilot answers one question: does contacting the customers Knowa picks keep more of them? Plan on about three months: a week to prepare, a 60-day outcome window, and time to read the result.

## Is this business a fit?

You need all of these:

- **Enough customers.** With a 30% cancellation rate and a 20% holdout you need roughly 5,000 customers to confirm a 15% cut in cancellations. With half held out it is nearer 3,100. Rarer outcomes need more.
- **A yes/no outcome** you can look up within 30 to 90 days, such as cancelled or renewed.
- **History.** At least a few hundred past customers who had the outcome, described as they were before it happened.
- **Someone to make contact**, and an owner who accepts leaving some customers alone.

If you are short on customers, test one action instead of four, or hold out half.

## Before you start

Write these down and get them agreed. Changing them after seeing results makes the results worthless.

- The outcome, and the date you will check it.
- The holdout share.
- The result that would make you continue, and the one that would make you stop.

Then:

- Confirm you have permission to use the data this way. Remove names, emails and anything the model doesn't need. A customer ID is enough.
- If you use AI help, tell the business that warning signs, counts, column names, common answers (such as Yes and No) and whatever they type go to the AI company you chose (Anthropic or Google). Never use Gemini's free tier for a real business: Google may use what is sent there, and people may read it. They shouldn't type customer names. Names, emails and customer IDs are never sent.
- If the business links a Google Sheet, it must be shared as "Anyone with the link can view". Anyone who has that link can read the sheet, so it should hold only what Knowa needs: no phone numbers or addresses.
- Remove columns filled in after the outcome, such as a cancellation reason. They make the model look perfect and useless.
- Train the model. If the project page says it isn't worth relying on, stop and improve the data first.
- Enter real costs for each action. Placeholder costs give placeholder rankings.

## During the pilot

1. Load the customer list and choose the holdout share.
2. Give the holdout to whoever runs other campaigns, so those skip them too.
3. Contact the list and log each follow-up.
4. Don't swap customers between groups, even for a good reason. If you must contact someone in the holdout, do it and let Knowa record it.
5. Don't stop early because the numbers look good. Early results swing widely.

## Reading the result

When the window closes, upload outcomes for both groups. Missing outcomes in one group can create a difference that isn't real.

| Verdict | What to do |
|---|---|
| Working | Compare the low end of the range with what the campaign cost. If it still pays, continue with a smaller holdout. |
| No clear effect | The effect is small or you need more customers. The range shows how big it could still be. |
| Making it worse | Stop. Contact can remind people to cancel. |
| Too early to tell | Keep going, or run another list. |

Keep a small holdout (5 to 10%) after a success. Effects fade, and this is how you find out.

## What a pilot doesn't show

It shows whether contact worked for these customers at this time. It doesn't show which part of the message did it, or whether it will work for a different kind of customer.
