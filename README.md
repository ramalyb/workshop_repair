# Workshop Repair (`workshop_repair`)

Adds workshop repair jobs to ERPNext Projects: one project per customer job, one repair job per material.

```
Project  JOB25
 ├─ JOB25-01  Valve, serial A101   tasks · spares · price · delivery · invoice
 ├─ JOB25-02  Valve, serial A102
 └─ ...
```

Tested on ERPNext version 15 and version 16.

## Install

Take a backup and try it on a test site first.

**Frappe Cloud:** put this folder in a GitHub repository, then Bench > Apps > Add App, deploy, and install it on the site.

**Own server:**

```bash
bench get-app https://github.com/ramalyb/workshop_repair
bench --site <site> install-app workshop_repair
bench --site <site> migrate
bench build --app workshop_repair && bench restart
```

## Set up (once)

1. **Service item.** Create a non-stock Item, for example `REP-VALVE`, for each repair type.
2. **Repair Type.** Valve, Packing and Piston Rod are created with example tasks. Correct the tasks, then set the service item, labour charge and the charge for returning a material unrepaired. Each task has a stage: Inspection, Repair or Testing. Changes apply to new jobs only.
3. **Workshop Repair Settings.** Set the spares warehouse, price list, workshop cost center and the markup for spares without a price.
4. **Spares.** On the valve's Item (e.g. `153643`) fill **Spares for Repair**, with type Standard or Occasional. For many valves use Data Import on Item.
5. **People.** Give technicians the role `Workshop Technician` and supervisors `Workshop Supervisor`. Every technician needs an Employee record with **User ID** set. Supervisors and sales also need the normal ERPNext roles for the documents they create (Projects User, Sales User, Stock User, Purchase User, Accounts User).
6. **Labour cost.** Add an Activity Cost per technician for the activity `Repair`.

## Daily use

| Step | Who | Where |
|---|---|---|
| Create a project with a customer, then **Repair Jobs > Add Materials**, one serial per line | Supervisor | Project |
| Start, pause and finish tasks, record the inspection, spares used and photos | Technician | My Jobs (phone) |
| **Repair Jobs > Quotation**: one line and one price per material, spares listed under it | Sales | Project |
| Submit the Sales Order made from the quotation: the jobs are approved | Sales | Quotation |
| **Repair Jobs > Order Missing Spares** | Supervisor or purchasing | Project |
| **Repair Jobs > Issue Used Spares** | Store | Project |
| **Repair Jobs > Deliver Ready Jobs / Invoice Delivered Jobs** | Sales or accounts | Project |

All buttons open a draft. Nothing is submitted for you.

### When a material is rejected

* **Before the order:** the occasional spares go into the first quotation.
* **After the order:** only that job goes on hold. On the Repair Job use **Extra Quotation**, then **Customer Approved**. The price of that line on the existing sales order goes up. Do not make a second sales order from the extra quotation; the app blocks it.
* **Customer declines:** More > **Customer Declined**. The line changes to the unrepaired charge and the material can be returned.

## Rules

* Unit price = labour charge + quoted spares × selling rate. Sales can change the rate on the quotation or order; that negotiated price is kept.
* Using more spares than quoted does not change the customer's price. It shows in the job's profit.
* To use a spare after the order without charging for it, add it with quoted quantity 0.
* Spares received on a purchase for one job are reserved for that job.
* Technicians do not see prices.
* Working time goes to draft Timesheets, one per technician per day, for a supervisor to submit.
* A job can be on one active delivery note only, and only when it is ready.
* Job numbers: type your own on the project (e.g. `JOB25`), or leave it empty to number automatically. It is fixed once materials are added.

## Notes

* Uninstalling deletes the repair jobs and materials. Sales, purchase and stock documents stay.
* Task **Technician** is separate from ERPNext's **Assign To**, so version 16's project overview may list repair tasks as Unassigned.
* The phone camera scanner needs the site to run on https.
