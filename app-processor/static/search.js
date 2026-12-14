const searchMode = document.getElementById("sv-search-mode");
const searchQuery = document.getElementById("sv-search-query");
const searchImage = document.getElementById("sv-search-image");
const searchButton = document.getElementById("sv-search-button");
const searchResults = document.getElementById("sv-search-results");
const searchStatus = document.getElementById("sv-search-status");

searchMode.addEventListener("change", () => {
    const imageMode = searchMode.value === "image";

    searchQuery.hidden = imageMode;
    searchImage.hidden = !imageMode;

    searchResults.replaceChildren();
    searchStatus.textContent = "";
});

function renderSearchResults(results) {
    searchResults.replaceChildren();

    for (const asset of results) {
        const card = document.createElement("div");
        card.className = "sv-result-card";

        const heading = document.createElement("h3");
        heading.textContent = asset.original_name;

        const mediaType = document.createElement("p");
        mediaType.className = "sv-media-type";
        mediaType.textContent = asset.media_type;

        const summary = document.createElement("p");
        summary.textContent =
            asset.summary || "No summary available.";

        const score = document.createElement("span");
        score.className = "sv-score";
        score.textContent =
            `Similarity: ${Number(asset.similarity).toFixed(3)}`;

        const tags = document.createElement("div");
        tags.className = "sv-tags";

        for (const tag of asset.metadata?.tags || []) {
            const element = document.createElement("span");

            element.textContent = tag;
            tags.appendChild(element);
        }

        card.append(
            heading,
            mediaType,
            summary,
            score,
            tags
        );

        const mediaButton = window.svMediaButton(asset);
        if (mediaButton) card.appendChild(mediaButton);
        searchResults.appendChild(card);
    }
}

async function performSearch() {
    const mode = searchMode.value;

    searchResults.replaceChildren();

    searchButton.disabled = true;
    searchButton.textContent = "Searching...";
    searchStatus.textContent = "Generating query embedding...";

    try {
        let response;

        if (mode === "image") {
            const file = searchImage.files[0];

            if (!file) {
                throw new Error("Please select an image.");
            }

            if (file.size > 5 * 1024 * 1024) {
                throw new Error("Image exceeds the 5 MiB limit.");
            }

            const formData = new FormData();
            formData.append("file", file);

            response = await window.svFetch("/assets/search/image", {
                method: "POST",
                body: formData
            });

        } else {
            const query = searchQuery.value.trim();

            if (!query) {
                throw new Error("Please enter a search query.");
            }

            response = await window.svFetch("/assets/search", {
                method: "POST",
                headers: {
                    "Content-Type": "application/json"
                },
                body: JSON.stringify({
                    query: query,
                    mode: mode,
                    limit: 10
                })
            });
        }

        const data = await response.json();

        if (!response.ok) {
            throw new Error(
                typeof data.detail === "string"
                    ? data.detail
                    : "Search request failed."
            );
        }

        renderSearchResults(data.results);

        searchStatus.textContent =
            data.count === 0
                ? "No results found."
                : `${data.count} matching assets found.`;

    } catch (error) {
        searchStatus.textContent = error.message;

    } finally {
        searchButton.disabled = false;
        searchButton.textContent = "Search";
    }
}

searchButton.addEventListener("click", performSearch);

searchQuery.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !searchButton.disabled) {
        event.preventDefault();
        performSearch();
    }
});
