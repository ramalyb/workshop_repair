# Workshop Repair (`workshop_repair`)

Adds workshop repair jobs to ERPNext Projects: one project per customer job, one repair job per material.

```
Project  ASP-1234
 ├─ 1234-01  Valve 153643   tasks · spares · price · delivery · invoice
 ├─ 1234-02  Valve 153643
 └─ ...
```

Repair features appear only on projects whose ID starts with the prefix in Workshop Repair Settings (`ASP`).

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

## Update from 0.1

Update the app on the bench and migrate the site (Frappe Cloud does both when you deploy and update). Existing jobs keep their old numbers. Then do setup step 3 below: without a Customer Goods Warehouse, receiving cannot be submitted.

## Set up (once)

1. **Service item.** Create a non-stock Item, for example `REP-VALVE`, for each repair type.
2. **Repair Type.** Valve, Packing and Piston Rod are created with example tasks. Correct the tasks, then set the service item, labour charge and the charge for returning a material unrepaired. Each task has a stage: Inspection, Repair or Testing. Changes apply to new jobs only.
3. **Workshop Repair Settings.** Check the project prefix. Set the **Customer Goods Warehouse** (create it in ERPNext first, separate from your own stock), the spares warehouse, price list, workshop cost center and the markup for spares without a price.
4. **Spares.** On the valve's Item (e.g. `153643`) fill **Spares for Repair**, with type Standard or Occasional. For many valves use Data Import on Item.
   **Kits:** on the kit's own Item tick **Is a Repair Kit** and list the spares inside. Choose *Stocked Kit* if you buy and stock it as one item, or *Made from Spares* if you put it together (that Item can be non-stock). Then add the kit to the valve or packing like any spare.
5. **Compressor lists.** In Workshop Repair Settings use **Find Makes and Models in Items** to fill the dropdowns from your item descriptions. Compressor stages 01 to 06 are created for you and can be edited in Compressor Stage. They describe the item and are separate from the repair stages (Inspection, Repair, Testing).
6. **People.** Give technicians the role `Workshop Technician` and supervisors `Workshop Supervisor`. Every technician needs an Employee record with **User ID** set. The store needs Stock User and Projects User. Supervisors and sales also need the normal ERPNext roles for the documents they create (Projects User, Sales User, Stock User, Purchase User, Accounts User).
7. **Labour cost.** Add an Activity Cost per technician for the activity `Repair`.

## Daily use

| Step | Who | Where |
|---|---|---|
| Create an ASP project with a customer | Supervisor | Project |
| **Repair Jobs > Receive Materials**: add the pieces, pick the previous job number for returning ones, submit, then mark the job numbers shown on the pieces | Store | Material Receiving |
| Start, pause and finish tasks, record the inspection, spares used and photos | Technician | My Jobs (phone) |
| **Repair Jobs > Quotation**: one line and one price per material, spares listed under it | Sales | Project |
| Submit the Sales Order made from the quotation: the jobs are approved | Sales | Quotation |
| **Repair Jobs > Order Missing Spares** | Supervisor or purchasing | Project |
| **Repair Jobs > Issue Used Spares** | Store | Project |
| **Repair Jobs > Deliver Ready Jobs / Invoice Delivered Jobs** | Sales or accounts | Project |

All buttons open a draft. Nothing is submitted for you.

### Receiving

* Submitting gives each piece its number (1234-01, 1234-02, ...), creates the repair jobs, and puts the pieces in the Customer Goods Warehouse at zero value. Later receivings for the same project continue the numbering.
* Stock uses one item per repair type, for example `Customer Valve`, created on first use. If serial numbers are active in Stock Settings, the material job number is the serial number. The report **Customer Goods in Workshop** lists every piece in both cases.
* A returning piece gets a new number. Pick the old one in **Previous Job No** so the history stays on one Workshop Material. For a piece repaired before this system, type the old number in the row's **Old Number**.
* To correct a mistake, cancel and amend before any work starts. The job numbers are kept.
* Submitting the Delivery Note takes the pieces out of the warehouse. Cancelling or returning it puts them back.

### Details from the item description

Hoerbiger Material No, OEM Material No, Type, Stage (shown as Compressor Stage), Compressor Make, Compressor Model, Compressor Serial No and Compressor Tag No are read from the part's Item description, written as `Label: value`. Missing details stay empty. To reuse details you typed on a Workshop Material, click **Save to Part No**: it adds the missing ones to the Item description for every new piece with that part number. It never changes what is already there, and it skips compressor serial and tag numbers. The user needs write access to Item (Item Manager role).

### Kits and Pick Parts

* **Pick Parts** on My Jobs and on the Repair Job lists every kit and spare linked to the part number. Before the quotation it sets what is needed. After the order it records what was used.
* A kit is always used and charged as a whole. A kit made from spares is priced at its own price if it has one, otherwise at the total of its spares.
* A part used but not quoted is recorded without changing the price. To charge for it use **More > Charge Unquoted Parts** on the Repair Job, then the extra quotation.
* Parts left over from an opened kit can be received back with a Stock Entry (Material Receipt) that names the Repair Job on the row. The kit still counts as used and the job's cost goes down.

### Spares and installed quantity

* On the Item, **Spares for Repair** lists the kits and spares fitted in the part, with the **Installed Qty** in one piece, at least 1. Kits count as 1.
* Each new job lists all of them with their installed quantity. Standard ones are quoted at that quantity; occasional ones start at 0 and are chosen in **Pick Parts**.
* To fill many part numbers at once use **Upload Spares List** (on the workspace or the Item list). Download the template or the current lists, edit in Excel and upload. The file is checked first and nothing is saved while any row has an error. Tick *Replace* to make the file the whole list of each part number in it.
* Only a Workshop Supervisor can change an installed quantity on a job. The change is saved on the Item for the next piece.
* **Quantity Above Installed** in Workshop Repair Settings decides what happens when a quoted or used quantity is more than installed: **Warn** (default) or **Block**.

### Repair steps

* **Valve:** Receiving, Dismantling, De-Greasing, Sand Blasting, Crack Testing, Pre-Inspection, Xylan Coating, Machining, Final Assembly, Leakage Testing, Final Inspection, Oil Dipping, Packaging. **Packing** has the same steps without Xylan Coating. Change them in Repair Type; a change applies to new jobs only.
* Receiving is done by submitting the Material Receiving. After Pre-Inspection the job waits for the customer's order.
* Sand Blasting, Crack Testing, Xylan Coating, Machining and Oil Dipping can be skipped with a reason.
* Pre-Inspection, Leakage Testing and Final Inspection cannot be finished until their report is complete. The leakage of a packing is the first part of its final report, so it is entered once.

### Inspection and test reports

* Five reports come ready: Valve Inspection, Valve Leak Test, Valve Final, Packing Inspection and Packing Final. Technicians fill them in on **My Jobs**. Rows marked * are needed to complete a report.
* Readings are compared with the limits while they are typed. Only a supervisor can set or change a limit, as a size and tolerance, e.g. 15.62 (-0.0/+0.03). It is kept for the part number; see **Part Limit** for the list and its history.
* The leak test and final reports must be complete before a job becomes Ready. After a failed result, retest, or have an approver accept it with a reason. The reason stays in the system; the printed report still shows the result as failed. Jobs that existed before the reports were installed are not held back.
* Approve and print from the Project: **Repair Jobs > Inspection and Test Reports**. Print one group report, one report per job, or both. The signature and stamp print only on approved reports. An approver can reopen a report to correct it.
* Submitting a quotation attaches the finished inspection reports as a PDF and the email window selects it. A quotation for a job without a finished report shows a warning. The PDF is replaced when the reports are approved; use **Attach Inspection Reports** to refresh it at any other time.
* **Setup:** in Workshop Repair Settings add the logos, the stamp and the approvers with their signatures. Without approvers, any Workshop Supervisor can approve. In each **Repair Report Template** enter the form number, date and revision, and change rows, limits, comments or photo names. To add a report, for example for piston rods, make a new template.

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
* Job numbers come from the project ID: ASP-1234 gives 1234-01 and so on.
* A job cannot start without receiving, and a piece cannot be received twice while it is still in the workshop.

## Notes

* Uninstalling deletes the repair jobs and materials. Sales, purchase and stock documents stay.
* Task **Technician** is separate from ERPNext's **Assign To**, so version 16's project overview may list repair tasks as Unassigned.
* The phone camera scanner needs the site to run on https.
