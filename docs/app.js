/**
 * Convert.com Blog URL Tracker - Frontend Application
 */

const DATA_BASE_URL = 'data';

let manifest = null;
let currentDayData = null;
let allDaysData = {};
let searchTerm = '';

function formatDate(dateStr) {
    const date = new Date(dateStr + 'T00:00:00');
    return date.toLocaleDateString('en-US', {
        weekday: 'long',
        year: 'numeric',
        month: 'long',
        day: 'numeric'
    });
}

function formatDateShort(dateStr) {
    const date = new Date(dateStr + 'T00:00:00');
    return date.toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        year: 'numeric'
    });
}

function formatTimestamp(isoString) {
    const date = new Date(isoString);
    return date.toLocaleString('en-US', {
        timeZone: 'America/New_York',
        month: 'short',
        day: 'numeric',
        year: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
        timeZoneName: 'short'
    });
}

function getTodayDate() {
    const now = new Date();
    const nyTime = new Date(now.toLocaleString('en-US', { timeZone: 'America/New_York' }));
    return nyTime.toISOString().split('T')[0];
}

async function fetchJSON(url) {
    try {
        const response = await fetch(url);
        if (!response.ok) {
            if (response.status === 404) {
                return null;
            }
            throw new Error(`HTTP ${response.status}`);
        }
        return await response.json();
    } catch (error) {
        console.error(`Failed to fetch ${url}:`, error);
        return null;
    }
}

async function loadManifest() {
    manifest = await fetchJSON(`${DATA_BASE_URL}/manifest.json`);
    return manifest;
}

async function loadDayData(date) {
    if (allDaysData[date]) {
        return allDaysData[date];
    }
    const data = await fetchJSON(`${DATA_BASE_URL}/days/${date}.json`);
    if (data) {
        allDaysData[date] = data;
    }
    return data;
}

function filterUrls(urls, term) {
    if (!term) return urls;
    const lowerTerm = term.toLowerCase();
    return urls.filter(u => 
        (u.url && u.url.toLowerCase().includes(lowerTerm)) ||
        (u.title && u.title.toLowerCase().includes(lowerTerm))
    );
}

function createUrlTable(urls) {
    if (!urls || urls.length === 0) {
        return '<div class="empty-state">No new pages found</div>';
    }

    const filteredUrls = filterUrls(urls, searchTerm);
    
    if (filteredUrls.length === 0) {
        return '<div class="no-results">No matching URLs found</div>';
    }

    let html = `
        <table class="url-table">
            <thead>
                <tr>
                    <th>URL</th>
                    <th>Title</th>
                    <th>Source</th>
                </tr>
            </thead>
            <tbody>
    `;

    for (const url of filteredUrls) {
        const displayUrl = url.url.replace(/^https?:\/\/(www\.)?/, '');
        const title = url.title || '—';
        const source = url.source || 'sitemap';
        
        html += `
            <tr>
                <td><a href="${escapeHtml(url.url)}" target="_blank" rel="noopener">${escapeHtml(displayUrl)}</a></td>
                <td class="url-title">${escapeHtml(title)}</td>
                <td><span class="url-source">${escapeHtml(source)}</span></td>
            </tr>
        `;
    }

    html += '</tbody></table>';
    return html;
}

function escapeHtml(text) {
    if (!text) return '';
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
}

function renderTodaySection() {
    const todayContent = document.getElementById('today-content');
    const todaySummary = document.getElementById('today-summary');
    
    if (!manifest || !manifest.days || manifest.days.length === 0) {
        todaySummary.textContent = 'No tracking data yet';
        todayContent.innerHTML = '<div class="baseline-notice">Tracking has not started yet. The first run will establish a baseline of existing pages.</div>';
        return;
    }

    const latestDay = manifest.days[0];
    const today = getTodayDate();
    
    if (latestDay.is_baseline) {
        todaySummary.textContent = `Baseline established on ${formatDateShort(latestDay.date)} · ${manifest.total_urls} pages tracked`;
        todayContent.innerHTML = '<div class="baseline-notice">Tracking started on this date. All existing pages were recorded as the baseline. Future runs will show only new pages.</div>';
        return;
    }

    const isToday = latestDay.date === today;
    const dateLabel = isToday ? 'Today' : formatDateShort(latestDay.date);
    
    if (latestDay.new_url_count === 0) {
        todaySummary.textContent = `${dateLabel}: No new pages · ${manifest.total_urls} total tracked`;
        todayContent.innerHTML = '<div class="empty-state">No new blog posts found on this date</div>';
        return;
    }

    todaySummary.textContent = `${dateLabel}: ${latestDay.new_url_count} new page${latestDay.new_url_count !== 1 ? 's' : ''} · ${manifest.total_urls} total tracked`;
    
    loadDayData(latestDay.date).then(dayData => {
        if (dayData && dayData.urls) {
            currentDayData = dayData;
            todayContent.innerHTML = createUrlTable(dayData.urls);
        }
    });
}

function renderHistorySection() {
    const historyContent = document.getElementById('history-content');
    
    if (!manifest || !manifest.days || manifest.days.length === 0) {
        historyContent.innerHTML = '<div class="empty-state">No history yet</div>';
        return;
    }

    let html = '';
    
    for (const day of manifest.days) {
        const countClass = day.is_baseline ? '' : (day.new_url_count > 0 ? 'new' : 'zero');
        let countText;
        
        if (day.is_baseline) {
            countText = 'Baseline';
        } else if (day.new_url_count === 0) {
            countText = 'No new pages';
        } else {
            countText = `${day.new_url_count} new page${day.new_url_count !== 1 ? 's' : ''}`;
        }
        
        html += `
            <div class="history-day" data-date="${day.date}">
                <div class="history-day-header" onclick="toggleHistoryDay('${day.date}')">
                    <span class="history-day-date">${formatDate(day.date)}</span>
                    <span class="history-day-count ${countClass}">${countText} <span class="expand-icon">›</span></span>
                </div>
                <div class="history-day-content" id="history-${day.date}">
                    <div class="loading">Loading...</div>
                </div>
            </div>
        `;
    }
    
    historyContent.innerHTML = html;
}

async function toggleHistoryDay(date) {
    const dayEl = document.querySelector(`.history-day[data-date="${date}"]`);
    const contentEl = document.getElementById(`history-${date}`);
    
    if (dayEl.classList.contains('expanded')) {
        dayEl.classList.remove('expanded');
        return;
    }
    
    dayEl.classList.add('expanded');
    
    const dayData = await loadDayData(date);
    
    if (!dayData) {
        contentEl.innerHTML = '<div class="empty-state">Failed to load data</div>';
        return;
    }
    
    if (dayData.is_baseline) {
        contentEl.innerHTML = '<div class="baseline-notice">This was the baseline run. All existing pages were recorded for future comparison.</div>';
        return;
    }
    
    if (!dayData.urls || dayData.urls.length === 0) {
        contentEl.innerHTML = '<div class="empty-state">No new pages on this date</div>';
        return;
    }
    
    contentEl.innerHTML = createUrlTable(dayData.urls);
}

function updateLastUpdated() {
    const el = document.getElementById('last-updated');
    if (manifest && manifest.last_updated) {
        el.textContent = formatTimestamp(manifest.last_updated);
    } else {
        el.textContent = '—';
    }
}

function setupSearch() {
    const searchInput = document.getElementById('search');
    let debounceTimer;
    
    searchInput.addEventListener('input', (e) => {
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(() => {
            searchTerm = e.target.value.trim();
            renderTodaySection();
            
            document.querySelectorAll('.history-day.expanded').forEach(el => {
                const date = el.dataset.date;
                const contentEl = document.getElementById(`history-${date}`);
                const dayData = allDaysData[date];
                if (dayData && dayData.urls) {
                    contentEl.innerHTML = createUrlTable(dayData.urls);
                }
            });
        }, 200);
    });
}

function setupExport() {
    document.getElementById('export-csv').addEventListener('click', () => {
        exportCSV();
    });
}

function exportCSV() {
    if (!manifest || !manifest.days) {
        alert('No data to export');
        return;
    }

    let csv = 'Date,URL,Title,Source,First Seen\n';
    
    const exportData = [];
    
    for (const day of manifest.days) {
        if (day.is_baseline) continue;
        
        const dayData = allDaysData[day.date];
        if (dayData && dayData.urls) {
            for (const url of dayData.urls) {
                const filtered = filterUrls([url], searchTerm);
                if (filtered.length > 0) {
                    exportData.push({
                        date: day.date,
                        url: url.url,
                        title: url.title || '',
                        source: url.source || 'sitemap',
                        first_seen: url.first_seen || day.date
                    });
                }
            }
        }
    }

    for (const row of exportData) {
        csv += `"${row.date}","${row.url}","${escapeCSV(row.title)}","${row.source}","${row.first_seen}"\n`;
    }

    const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
    const link = document.createElement('a');
    link.href = URL.createObjectURL(blob);
    link.download = `convert-blog-new-urls-${getTodayDate()}.csv`;
    link.click();
}

function escapeCSV(text) {
    if (!text) return '';
    return text.replace(/"/g, '""');
}

function setupMethodology() {
    const toggleBtn = document.getElementById('toggle-methodology');
    const content = document.getElementById('methodology-content');
    
    toggleBtn.addEventListener('click', () => {
        content.classList.toggle('hidden');
        toggleBtn.textContent = content.classList.contains('hidden') 
            ? 'About this tracker' 
            : 'Hide details';
    });
}

async function preloadAllDays() {
    if (!manifest || !manifest.days) return;
    
    for (const day of manifest.days) {
        if (!day.is_baseline && day.new_url_count > 0) {
            await loadDayData(day.date);
        }
    }
}

async function init() {
    await loadManifest();
    
    if (manifest) {
        renderTodaySection();
        renderHistorySection();
        updateLastUpdated();
        
        preloadAllDays();
    } else {
        document.getElementById('today-summary').textContent = 'Unable to load data';
        document.getElementById('today-content').innerHTML = '<div class="empty-state">Could not load tracking data. The tracker may not have run yet.</div>';
        document.getElementById('history-content').innerHTML = '';
    }
    
    setupSearch();
    setupExport();
    setupMethodology();
}

document.addEventListener('DOMContentLoaded', init);
