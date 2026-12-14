(() => {
    'use strict';
    const supported = new Set(['image/jpeg', 'image/png', 'application/pdf', 'audio/mpeg', 'audio/wav', 'audio/x-wav', 'video/mp4']);
    const dialog = document.getElementById('media-dialog');
    const body = document.getElementById('media-body');
    const title = document.getElementById('media-title');
    const status = document.getElementById('media-status');
    let version = 0;
    function clear() {
        version++;
        for (const player of body.querySelectorAll('audio,video')) {
            player.pause(); player.removeAttribute('src'); player.load();
        }
        body.replaceChildren();
        status.textContent = '';
    }
    dialog.addEventListener('close', clear);
    document.getElementById('media-close').addEventListener('click', () => dialog.close());
    async function open(asset) {
        clear();
        const current = version;
        const url = '/assets/' + encodeURIComponent(asset.id) + '/content';
        title.textContent = asset.original_name;
        status.textContent = 'Checking media access...';
        if (!dialog.open) dialog.showModal();
        try {
            const response = await window.svFetch(url, {method: 'HEAD'});
            if (current !== version || !dialog.open) return;
            if (!response.ok) throw new Error('Media unavailable.');
            let element;
            if (asset.media_type.startsWith('image/')) {
                element = document.createElement('img'); element.alt = asset.original_name;
            } else if (asset.media_type.startsWith('audio/') || asset.media_type === 'video/mp4') {
                element = document.createElement(asset.media_type === 'video/mp4' ? 'video' : 'audio');
                element.controls = true; element.preload = 'metadata';
            } else {
                // Use the browser's built-in PDF viewer in a separate tab.
                status.textContent = 'Open the PDF in your browser.';
            }
            if (element) {
                element.addEventListener('error', () => {status.textContent = 'Unable to display this media. Check your session or file format.';});
                element.src = url;
                body.append(element);
                status.textContent = '';
            }
            const link = document.createElement('a');
            link.href = url; link.target = '_blank'; link.rel = 'noopener noreferrer';
            link.textContent = asset.media_type === 'application/pdf' ? 'Open PDF' : 'Open original media';
            link.className = 'btn btn-sm btn-outline-primary mt-3';
            body.append(link);
            if (asset.media_type === 'application/pdf') {
                const download = document.createElement('a');
                download.href = url; download.download = asset.original_name;
                download.textContent = 'Download PDF';
                download.className = 'btn btn-sm btn-outline-secondary mt-3 ms-2';
                body.append(download);
            }
        } catch (error) {
            if (current === version) status.textContent = error.message;
        }
    }
    window.svMediaButton = asset => {
        if (!supported.has(asset.media_type) || (asset.status && asset.status !== 'done') || !/^[0-9a-f-]{36}$/i.test(asset.id)) return null;
        const button = document.createElement('button');
        button.type = 'button'; button.className = 'btn btn-sm btn-outline-primary mt-2';
        button.textContent = asset.media_type === 'application/pdf' ? 'View PDF' : asset.media_type.startsWith('image/') ? 'Preview image' : 'Play media';
        button.addEventListener('click', () => open(asset));
        return button;
    };
})();
