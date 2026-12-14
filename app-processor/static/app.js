const form = document.getElementById("upload-form");
const fileInput = document.getElementById("file-input");
const message = document.getElementById("upload-message");
const uploadButton = document.getElementById("upload-button");
const connection = document.getElementById("connection");

let refreshing = false;

function formatSize(bytes) {
    if (bytes < 1024) {
        return `${bytes} B`;
    }

    if (bytes < 1024 * 1024) {
        return `${(bytes / 1024).toFixed(1)} KB`;
    }

    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function updateStatistics(assets) {
    document.getElementById("total-count").textContent =
        assets.length;

    const statuses = [
        "pending", "processing", "done", "failed"
    ];

    for (const status of statuses) {
        document.getElementById(
            `${status}-count`
        ).textContent = assets.filter(
            asset => asset.status === status
        ).length;
    }
}

function renderAssets(assets) {
    const table = document.getElementById("asset-table");

    const expanded = new Set(
        Array.from(table.querySelectorAll("details[open]"))
            .map(element => element.dataset.assetId)
    );

    table.replaceChildren();

    if (assets.length === 0) {
        const row = table.insertRow();
        const cell = row.insertCell();

        cell.colSpan = 5;
        cell.textContent = "No assets uploaded yet.";
        return;
    }

    for (const asset of assets) {
        const row = table.insertRow();

        row.insertCell().textContent = asset.original_name;
        row.insertCell().textContent = asset.media_type;
        row.insertCell().textContent = formatSize(asset.size_bytes);

        const statusCell = row.insertCell();
        const badge = document.createElement("span");

        badge.className = "status " + asset.status;
        badge.textContent = asset.status.toUpperCase();

        statusCell.appendChild(badge);

        const resultsCell = row.insertCell();

        const details = document.createElement("details");
        details.dataset.assetId = asset.id;
        details.open = expanded.has(asset.id);

        const label = document.createElement("summary");
        label.textContent = "View results";

        const metadata = document.createElement("pre");

        metadata.textContent = JSON.stringify(
            {
                summary: asset.summary,
                metadata: asset.metadata,
                error: asset.error_message
            },
            null,
            2
        );

        details.append(label, metadata);
        resultsCell.appendChild(details);
        const mediaButton = window.svMediaButton(asset);
        if (mediaButton) resultsCell.appendChild(mediaButton);
    }
}

async function loadAssets() {
    if (refreshing) {
        return;
    }

    refreshing = true;

    try {
        const response = await window.svFetch("/assets", {
            cache: "no-store"
        });

        if (!response.ok) {
            throw new Error("Unable to retrieve assets");
        }

        const assets = await response.json();

        updateStatistics(assets);
        renderAssets(assets);

        connection.textContent = "API connected";

    } catch (error) {
        connection.textContent = "API unavailable";
        console.error(error);

    } finally {
        refreshing = false;
    }
}

form.addEventListener("submit", async (event) => {
    event.preventDefault();

    const file = fileInput.files[0];

    if (!file) {
        message.textContent = "Please select a file.";
        return;
    }

    if (file.size > 20 * 1024 * 1024) {
        message.textContent = "File exceeds 20 MB limit.";
        return;
    }

    const data = new FormData();
    data.append("file", file);

    uploadButton.disabled = true;
    message.textContent = "Uploading asset...";

    try {
        const response = await window.svFetch("/assets/upload", {
            method: "POST",
            body: data
        });

        const result = await response.json();

        if (!response.ok) {
            throw new Error(
                typeof result.detail === "string"
                    ? result.detail
                    : "Upload failed"
            );
        }

        message.textContent =
            "Asset accepted for background processing.";

        form.reset();
        await loadAssets();

    } catch (error) {
        message.textContent = error.message;

    } finally {
        uploadButton.disabled = false;
    }
});

loadAssets();

setInterval(loadAssets, 2000);
