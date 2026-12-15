(() => {
    "use strict";

    const byId = id => document.getElementById(id);
    const panel = byId("business-panel");

    if (!panel) return;

    let refreshing = false;

    function renderSummary(summary) {
        byId("business-count").textContent = summary.receipt_count;
        byId("business-included").textContent = summary.included_count;
        byId("business-review").textContent = summary.review_count;

        const totals = byId("business-totals");
        totals.replaceChildren();

        if (!summary.totals.length) {
            totals.textContent = "No expenses";
        }

        for (const item of summary.totals) {
            const value = document.createElement("strong");
            value.textContent = `${item.currency} ${item.total}`;
            totals.appendChild(value);
        }

        const categories = byId("business-categories");
        categories.replaceChildren();

        if (!summary.categories.length) {
            categories.textContent = "No spending data yet.";
        }

        for (const item of summary.categories) {
            const row = document.createElement("div");
            row.className = "business-category";

            const label = document.createElement("span");
            label.textContent = item.category;

            const amount = document.createElement("strong");
            amount.textContent = `${item.currency} ${item.total}`;

            row.append(label, amount);
            categories.appendChild(row);
        }
    }

    function renderExpenses(expenses) {
        const table = byId("business-rows");
        table.replaceChildren();

        if (!expenses.length) {
            const row = table.insertRow();
            const cell = row.insertCell();
            cell.colSpan = 11;
            cell.textContent = "No receipts processed yet.";
            return;
        }

        for (const expense of expenses) {
            const row = table.insertRow();

            const values = [
                expense.merchant ?? "Unknown",
                expense.transaction_date ?? "Unknown",
                expense.category ?? "Other",
                expense.subtotal ?? "--",
                expense.tax ?? "--",
                expense.tip ?? "--",
                expense.fees ?? "--",
                expense.discount ?? "--",
                expense.total ?? "--",
                expense.currency ?? "--"
            ];

            for (const value of values) {
                row.insertCell().textContent = value;
            }

            const status = row.insertCell();
            const label = document.createElement("span");

            label.className = expense.needs_review
                ? "status pending"
                : "status done";

            label.textContent = expense.needs_review
                ? "Needs review"
                : "Included";

            status.appendChild(label);

            if (expense.validation_warnings?.length) {
                const warning = document.createElement("small");
                warning.className = "d-block mt-1";
                warning.textContent =
                    expense.validation_warnings.join("; ");

                status.appendChild(warning);
            }
        }
    }

    function clearBusiness() {
        byId("business-count").textContent = "--";
        byId("business-included").textContent = "--";
        byId("business-review").textContent = "--";
        byId("business-totals").textContent = "--";
        byId("business-categories").replaceChildren();
        byId("business-rows").replaceChildren();
    }

    async function loadBusiness() {
        if (refreshing || panel.closest("main")?.hidden) return;
        if (typeof window.svFetch !== "function") return;

        refreshing = true;

        try {
            const responses = await Promise.all([
                window.svFetch("/business/summary", {
                    cache: "no-store"
                }),
                window.svFetch("/business/expenses", {
                    cache: "no-store"
                })
            ]);

            if (!responses.every(response => response.ok)) {
                throw new Error("Unable to retrieve expenses.");
            }

            const [summary, expenses] = await Promise.all(
                responses.map(response => response.json())
            );

            renderSummary(summary);
            renderExpenses(expenses);

            byId("business-status").textContent =
                "Expense records up to date.";

        } catch (error) {
            clearBusiness();
            byId("business-status").textContent =
                "Expense dashboard unavailable.";
        } finally {
            refreshing = false;
        }
    }

    async function exportExpenses() {
        const button = byId("business-export");
        button.disabled = true;

        try {
            const response = await window.svFetch(
                "/business/export.csv",
                { cache: "no-store" }
            );

            if (!response.ok) {
                throw new Error("Export failed.");
            }

            const blob = await response.blob();
            const url = URL.createObjectURL(blob);

            const link = document.createElement("a");
            link.href = url;
            link.download = "smartvault-expenses.csv";

            document.body.appendChild(link);
            link.click();
            link.remove();

            setTimeout(() => URL.revokeObjectURL(url), 1000);

            byId("business-status").textContent =
                "Expense export prepared.";

        } catch (error) {
            byId("business-status").textContent =
                "Unable to export expenses.";
        } finally {
            button.disabled = false;
        }
    }

    byId("business-refresh").addEventListener(
        "click", loadBusiness
    );

    byId("business-export").addEventListener(
        "click", exportExpenses
    );

    loadBusiness();
    setInterval(loadBusiness, 5000);
})();
