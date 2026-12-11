/**
 * 图片浏览器 - 单列布局 + 虚拟列表懒加载
 */
(function () {
    'use strict';

    var API_BASE = '.';
    var HISTORY_KEY = 'imgbrowser_dir_history';
    var MODE_KEY = 'imgbrowser_random_mode';
    var MAX_HISTORY = 10;
    var BUFFER_ITEMS = 10;
    var ESTIMATED_HEIGHT = 300;
    var ITEM_GAP = 2;
    var PAGE_SIZE = 100;

    var $ = function (sel) { return document.querySelector(sel); };
    var welcomeScreen = $('#welcome-screen');
    var browseScreen = $('#browse-screen');
    var dirModal = $('#dir-modal');
    var deleteModal = $('#delete-modal');
    var viewerModal = $('#viewer-modal');
    var masonryEl = $('#masonry');
    var masonryScroll = $('#masonry-scroll');
    var loadingIndicator = $('#loading-indicator');
    var dirList = $('#dir-list');
    var dirPathInput = $('#dir-path-input');
    var dirCurrentPath = $('#dir-current-path');
    var btnSelectCurrent = $('#btn-select-current');
    var browseTitle = $('#browse-title');
    var browseCount = $('#browse-count');
    var viewerImage = $('#viewer-image');
    var deleteFilename = $('#delete-filename');
    var toastEl = $('#toast');
    var btnViewerGroup = $('#btn-viewer-group');
    var groupPanel = $('#group-panel');
    var groupPanelTitle = $('#group-panel-title');
    var groupFilmstrip = $('#group-filmstrip');
    var btnGroupCollapse = $('#btn-group-collapse');
    var dirHistoryEl = $('#dir-history');
    var dirHistoryList = $('#dir-history-list');
    var btnClearHistory = $('#btn-clear-history');
    var modeRandomToggle = $('#mode-random-toggle');
    var modeToggleLabels = document.querySelectorAll('.mode-toggle-label');

    var currentDirPath = '';
    var currentBrowseDir = ''; // 当前浏览目录，用于区分跨目录的图片 URL
    var images = [];           // 稀疏数组：长度 = total，未加载槽位为 null
    var listTotal = 0;         // 服务端声明的总张数（分页 total）
    var deletedCount = 0;      // 本会话内软删除计数
    var pageFetches = new Map(); // pageOffset -> Promise
    var pendingDeleteId = null;
    var visibleItems = new Map(); // idx -> imageId
    var listGeneration = 0;    // 每次选择目录递增，丢弃过期分页/缩略图回调
    var renderSeq = 0;         // 虚拟列表渲染序号，只让最后一次结果落地

    // ============================
    // 动态高度追踪
    // ============================
    var itemHeights = [];      // 每个item的实际高度（加载后更新）
    var positionCache = [];    // 累积位置缓存 positionCache[i] = sum(heights[0..i-1])
    var cacheValid = false;    // 位置缓存是否有效

    function invalidateCache() {
        cacheValid = false;
    }

    function rebuildPositionCache() {
        positionCache = new Array(images.length + 1);
        positionCache[0] = 0;
        for (var i = 0; i < images.length; i++) {
            var h = itemHeights[i] || ESTIMATED_HEIGHT;
            // 非最后一项，加上间距
            positionCache[i + 1] = positionCache[i] + h + (i < images.length - 1 ? ITEM_GAP : 0);
        }
        cacheValid = true;
    }

    function getItemTop(idx) {
        if (!cacheValid) rebuildPositionCache();
        return positionCache[idx] || 0;
    }

    function getTotalHeight() {
        if (!cacheValid) rebuildPositionCache();
        return positionCache[images.length] || 0;
    }

    // 二分查找：给定 scrollTop，找到对应的起始索引
    function findStartIndex(scrollTop) {
        if (!cacheValid) rebuildPositionCache();
        var lo = 0, hi = images.length;
        while (lo < hi) {
            var mid = (lo + hi) >> 1;
            if (positionCache[mid + 1] <= scrollTop) lo = mid + 1;
            else hi = mid;
        }
        return lo;
    }

    function updateItemHeight(idx, newHeight) {
        var oldHeight = itemHeights[idx] || ESTIMATED_HEIGHT;
        if (oldHeight === newHeight) return;
        itemHeights[idx] = newHeight;
        invalidateCache();

        // 更新容器总高度
        masonryEl.style.height = getTotalHeight() + 'px';

        // 更新当前item的高度
        var el = document.getElementById('item-' + idx);
        if (el) el.style.height = newHeight + 'px';

        // 更新所有可见的后续item的top位置
        visibleItems.forEach(function (_, i) {
            if (i > idx) {
                var laterEl = document.getElementById('item-' + i);
                if (laterEl) laterEl.style.top = getItemTop(i) + 'px';
            }
        });
    }

    // ============================
    // IntersectionObserver 懒加载（fetch 请求以读取响应头中的元数据）
    // ============================
    function revokeImgObjectUrl(img) {
        if (!img) return;
        var src = img.getAttribute('src') || '';
        if (src.indexOf('blob:') === 0) {
            URL.revokeObjectURL(src);
            img.removeAttribute('src');
        }
    }

    function teardownItemElement(el) {
        if (!el) return;
        var img = el.querySelector('img');
        if (img) {
            lazyObserver.unobserve(img);
            revokeImgObjectUrl(img);
        }
        el.remove();
    }

    var lazyObserver = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
            if (entry.isIntersecting) {
                var imgEl = entry.target;
                var url = imgEl.dataset.lazySrc;
                var index = parseInt(imgEl.dataset.index, 10);
                if (url) {
                    delete imgEl.dataset.lazySrc;
                    lazyObserver.unobserve(imgEl);
                    var gen = listGeneration;
                    var imageId = imgEl.dataset.imageId || '';
                    fetch(url)
                        .then(function (res) {
                            if (!res.ok) throw new Error('thumbnail ' + res.status);
                            if (gen !== listGeneration) return null;
                            var current = images[index];
                            if (!current || (imageId && current.id !== imageId)) return null;
                            var w = parseInt(res.headers.get('X-Image-Width'), 10) || 0;
                            var h = parseInt(res.headers.get('X-Image-Height'), 10) || 0;
                            var s = parseInt(res.headers.get('X-Image-Size'), 10) || 0;
                            if (w > 0 && h > 0) {
                                current.width = w;
                                current.height = h;
                                var containerWidth = masonryEl.clientWidth - 2 * ITEM_GAP;
                                var realH = Math.max(100, containerWidth / (w / h));
                                updateItemHeight(index, Math.round(realH));
                            }
                            if (s > 0) current.size = s;
                            var infoEl = imgEl.parentElement && imgEl.parentElement.querySelector('.masonry-item-info');
                            if (infoEl && images[index]) infoEl.textContent = formatInfoText(images[index]);
                            return res.blob();
                        })
                        .then(function (blob) {
                            if (!blob) return;
                            var objectUrl = URL.createObjectURL(blob);
                            // 条目已滚出/销毁，或目录已切换时立即释放
                            if (gen !== listGeneration || !imgEl.isConnected) {
                                URL.revokeObjectURL(objectUrl);
                                return;
                            }
                            var current = images[index];
                            if (!current || (imageId && current.id !== imageId)) {
                                URL.revokeObjectURL(objectUrl);
                                return;
                            }
                            revokeImgObjectUrl(imgEl);
                            imgEl.src = objectUrl;
                        })
                        .catch(function () {
                            if (gen !== listGeneration || !imgEl.isConnected) return;
                            imgEl.classList.add('loaded');
                            imgEl.style.display = 'none';
                        });
                }
            }
        });
    }, {
        root: masonryScroll,
        rootMargin: '200px 0px',
        threshold: 0
    });

    // ============================
    // API 工具
    // ============================
    function api(method, path, body) {
        var opts = { method: method, headers: { 'Content-Type': 'application/json' } };
        if (body) opts.body = JSON.stringify(body);
        return fetch(API_BASE + path, opts)
            .then(function (res) {
                return res.json().then(function (data) {
                    if (!res.ok) throw new Error(data.detail || '请求失败');
                    return data;
                });
            });
    }

    function showToast(msg, duration) {
        duration = duration || 2000;
        toastEl.textContent = msg;
        toastEl.style.display = 'block';
        setTimeout(function () { toastEl.style.display = 'none'; }, duration);
    }

    function escapeHtml(str) {
        var div = document.createElement('div');
        div.textContent = str;
        return div.innerHTML;
    }

    function formatInfoText(img) {
        var parts = [];
        parts.push(img.filename || '');
        if (img.size != null) parts.push(formatSize(img.size));
        if (img.width > 0 && img.height > 0) parts.push(img.width + 'x' + img.height);
        return parts.join(' · ');
    }

    // 瀑布流展示宽度（设备像素），供服务端把缩略图钳到列宽
    function waterfallDisplayWidthPx() {
        var cssW = masonryEl.clientWidth - 2 * ITEM_GAP;
        if (!(cssW > 0)) {
            cssW = Math.min(window.innerWidth || 800, 800) - 2 * ITEM_GAP;
        }
        var dpr = window.devicePixelRatio || 1;
        return Math.max(1, Math.round(cssW * dpr));
    }

    // 把当前目录写入查询串，避免切换目录后复用上一目录的同名相对路径缓存
    function withDirCacheKey(url) {
        var sep = url.indexOf('?') >= 0 ? '&' : '?';
        return url + sep + 'd=' + encodeURIComponent(currentBrowseDir || '');
    }

    function formatSize(bytes) {
        if (bytes < 1024) return bytes + 'B';
        if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + 'KB';
        return (bytes / (1024 * 1024)).toFixed(1) + 'MB';
    }

    function switchScreen(show) {
        welcomeScreen.classList.remove('active');
        browseScreen.classList.remove('active');
        show.classList.add('active');
    }

    // ============================
    // 排序模式（随机 / 顺序）
    // ============================
    function isRandomMode() {
        return modeRandomToggle ? modeRandomToggle.checked : true;
    }

    function updateModeToggleUI() {
        var random = isRandomMode();
        modeToggleLabels.forEach(function (label) {
            var active = label.dataset.mode === (random ? 'random' : 'sequential');
            label.classList.toggle('active', active);
        });
    }

    function loadModePreference() {
        try {
            var saved = localStorage.getItem(MODE_KEY);
            if (saved === 'sequential' && modeRandomToggle) {
                modeRandomToggle.checked = false;
            }
        } catch (e) { /* ignore */ }
        updateModeToggleUI();
    }

    function saveModePreference() {
        try {
            localStorage.setItem(MODE_KEY, isRandomMode() ? 'random' : 'sequential');
        } catch (e) { /* ignore */ }
        updateModeToggleUI();
    }

    // ============================
    // 目录历史（localStorage，最多 10 条）
    // ============================
    function loadHistory() {
        try {
            var raw = localStorage.getItem(HISTORY_KEY);
            var list = raw ? JSON.parse(raw) : [];
            return Array.isArray(list) ? list.filter(function (p) { return typeof p === 'string' && p; }) : [];
        } catch (e) {
            return [];
        }
    }

    function saveHistory(list) {
        try {
            localStorage.setItem(HISTORY_KEY, JSON.stringify(list.slice(0, MAX_HISTORY)));
        } catch (e) { /* 存储不可用时静默忽略 */ }
    }

    function addToHistory(path) {
        if (!path) return;
        var list = loadHistory().filter(function (p) { return p !== path; });
        list.unshift(path);
        saveHistory(list);
        renderHistory();
    }

    function clearHistory() {
        try { localStorage.removeItem(HISTORY_KEY); } catch (e) { /* ignore */ }
        renderHistory();
    }

    function renderHistory() {
        var list = loadHistory();
        if (list.length === 0) {
            dirHistoryEl.style.display = 'none';
            dirHistoryList.innerHTML = '';
            return;
        }
        dirHistoryEl.style.display = 'flex';
        dirHistoryList.innerHTML = '';
        list.forEach(function (path) {
            var item = document.createElement('div');
            item.className = 'dir-history-item';
            item.textContent = path;
            item.title = path;
            item.addEventListener('click', function () { selectDirectory(path); });
            dirHistoryList.appendChild(item);
        });
    }

    // ============================
    // 目录选择
    // ============================
    function loadDirs(path, onFail) {
        var url = API_BASE + '/api/dirs';
        if (path) url += '?path=' + encodeURIComponent(path);
        fetch(url)
            .then(function (res) { return res.json(); })
            .then(function (data) {
                if (data.detail) throw new Error(data.detail);
                currentDirPath = data.path;
                dirCurrentPath.textContent = currentDirPath;
                btnSelectCurrent.disabled = false;
                dirList.innerHTML = '';
                if (data.parent !== null && data.parent !== undefined) {
                    var pi = document.createElement('div');
                    pi.className = 'dir-item';
                    pi.innerHTML = '<span class="dir-item-name"><span class="dir-item-icon">&#128193;</span> ..</span><span class="dir-item-parent">返回上级</span>';
                    pi.addEventListener('click', function () { loadDirs(data.parent); });
                    dirList.appendChild(pi);
                }
                data.dirs.forEach(function (dir) {
                    var item = document.createElement('div');
                    item.className = 'dir-item';
                    item.innerHTML = '<span class="dir-item-name"><span class="dir-item-icon">&#128193;</span> ' + escapeHtml(dir.name) + '</span>';
                    // 单击进入子目录
                    item.addEventListener('click', function () { loadDirs(dir.path); });
                    // 双击直接选择该目录并开始浏览
                    item.addEventListener('dblclick', function (e) {
                        e.stopPropagation();
                        closeDirModal();
                        selectDirectory(dir.path);
                    });
                    dirList.appendChild(item);
                });
            })
            .catch(function (e) {
                if (onFail) { onFail(); return; }
                showToast('加载目录失败: ' + e.message);
            });
    }

    function loadRoots() {
        currentDirPath = '';
        dirCurrentPath.textContent = '';
        btnSelectCurrent.disabled = true;
        dirList.innerHTML = '';
        fetch(API_BASE + '/api/roots')
            .then(function (res) { return res.json(); })
            .then(function (data) {
                if (data.detail) throw new Error(data.detail);
                if (data.roots.length === 0) {
                    dirList.innerHTML = '<div class="dir-item" style="color:var(--text-muted);cursor:default">无可用根目录</div>';
                    return;
                }
                // 只有一个根时直接进入
                if (data.roots.length === 1) {
                    loadDirs(data.roots[0].path);
                    return;
                }
                data.roots.forEach(function (root) {
                    var item = document.createElement('div');
                    item.className = 'dir-item';
                    item.innerHTML = '<span class="dir-item-name"><span class="dir-item-icon">&#128193;</span> ' + escapeHtml(root.name) + '</span>';
                    item.addEventListener('click', function () { loadDirs(root.path); });
                    dirList.appendChild(item);
                });
            })
            .catch(function (e) { showToast('加载根目录失败: ' + e.message); });
    }

    function openDirModal() {
        dirModal.style.display = 'flex';
        dirPathInput.value = '';
        var lastPath = loadHistory()[0];
        if (lastPath) {
            loadDirs(lastPath, loadRoots);
        } else {
            loadRoots();
        }
    }
    function closeDirModal() { dirModal.style.display = 'none'; }

    // ============================
    // 虚拟列表 + 分页加载
    // ============================
    function applyPage(offset, pageImages) {
        if (!pageImages || !pageImages.length) return;
        for (var i = 0; i < pageImages.length; i++) {
            var idx = offset + i;
            if (idx >= images.length) break;
            var incoming = pageImages[i];
            var alreadyDeleted = !!(images[idx] && images[idx].deleted);
            // 保留本会话软删除标记；服务端墓碑也视为已删除，槽位不下移
            if (alreadyDeleted || incoming.deleted) {
                incoming.deleted = true;
                if (!alreadyDeleted) deletedCount += 1;
            }
            images[idx] = incoming;
        }
    }

    function fetchImagePage(offset) {
        var pageOffset = Math.floor(offset / PAGE_SIZE) * PAGE_SIZE;
        if (pageFetches.has(pageOffset)) return pageFetches.get(pageOffset);

        var gen = listGeneration;
        var url = '/api/images?offset=' + pageOffset + '&limit=' + PAGE_SIZE +
            '&random=' + (isRandomMode() ? 'true' : 'false');
        var promise = api('GET', url)
            .then(function (data) {
                if (gen !== listGeneration) return data;
                // 本会话以 select 时的 total 为虚拟列表长度；删除用本地 tombstone，不随服务端 total 收缩
                applyPage(data.offset, data.images);
                return data;
            })
            .catch(function (e) {
                if (gen === listGeneration) showToast('加载分页失败: ' + e.message);
                throw e;
            })
            .finally(function () {
                if (gen === listGeneration && pageFetches.get(pageOffset) === promise) {
                    pageFetches.delete(pageOffset);
                }
            });

        pageFetches.set(pageOffset, promise);
        return promise;
    }

    function ensurePagesLoaded(startIdx, endIdx) {
        var pending = [];
        var seen = {};
        for (var i = startIdx; i < endIdx; i++) {
            if (images[i]) continue;
            var pageOffset = Math.floor(i / PAGE_SIZE) * PAGE_SIZE;
            if (seen[pageOffset]) continue;
            seen[pageOffset] = true;
            pending.push(fetchImagePage(pageOffset));
        }
        if (pending.length === 0) return Promise.resolve();
        return Promise.all(pending);
    }

    function resetListState(total, firstOffset, firstPage) {
        listTotal = total || 0;
        deletedCount = 0;
        pageFetches.clear();
        images = new Array(listTotal);
        for (var i = 0; i < listTotal; i++) images[i] = null;
        applyPage(firstOffset || 0, firstPage || []);
        itemHeights = new Array(listTotal);
        invalidateCache();
    }

    function selectDirectory(path) {
        listGeneration += 1;
        var gen = listGeneration;
        pageFetches.clear();
        loadingIndicator.style.display = 'flex';
        switchScreen(browseScreen);
        masonryScroll.scrollTop = 0;
        api('POST', '/api/select', {
            path: path,
            random: isRandomMode(),
            offset: 0,
            limit: PAGE_SIZE
        })
            .then(function (data) {
                if (gen !== listGeneration) return;
                addToHistory(data.directory);
                currentBrowseDir = data.directory || path || '';
                resetListState(data.total, data.offset, data.images);
                browseTitle.textContent = data.directory.split(/[/\\]/).pop() || data.directory;
                browseCount.textContent = getActiveImageCount() + ' 张';

                // 清空并重新渲染（先释放可见条目的 blob URL / 观察器）
                visibleItems.forEach(function (_, idx) {
                    teardownItemElement(document.getElementById('item-' + idx));
                });
                masonryEl.innerHTML = '';
                visibleItems.clear();
                masonryEl.style.height = getTotalHeight() + 'px';
                onScroll();
            })
            .catch(function (e) {
                if (gen !== listGeneration) return;
                showToast('加载图片失败: ' + e.message);
                switchScreen(welcomeScreen);
            })
            .finally(function () {
                if (gen !== listGeneration) return;
                loadingIndicator.style.display = 'none';
            });
    }

    var scrollRafId = 0;
    function onScroll() {
        if (scrollRafId) return;
        scrollRafId = requestAnimationFrame(function () {
            scrollRafId = 0;
            renderVisibleItems();
        });
    }

    function renderVisibleItems() {
        var seq = ++renderSeq;
        var gen = listGeneration;
        var scrollTop = masonryScroll.scrollTop;
        var viewportH = masonryScroll.clientHeight;

        // 用二分查找定位可见范围
        var startIdx = Math.max(0, findStartIndex(scrollTop) - BUFFER_ITEMS);
        var endIdx = Math.min(images.length, findStartIndex(scrollTop + viewportH) + BUFFER_ITEMS + 1);

        // 先确保可见范围对应分页已加载，再渲染 DOM
        ensurePagesLoaded(startIdx, endIdx).then(function () {
            if (seq !== renderSeq || gen !== listGeneration) return;

            // 滚动可能已移动：用当前滚动位置重算范围
            scrollTop = masonryScroll.scrollTop;
            viewportH = masonryScroll.clientHeight;
            startIdx = Math.max(0, findStartIndex(scrollTop) - BUFFER_ITEMS);
            endIdx = Math.min(images.length, findStartIndex(scrollTop + viewportH) + BUFFER_ITEMS + 1);

            // 移除离开可见范围的条目
            var toRemove = [];
            visibleItems.forEach(function (id, idx) {
                if (idx < startIdx || idx >= endIdx) toRemove.push(idx);
            });
            toRemove.forEach(function (idx) {
                teardownItemElement(document.getElementById('item-' + idx));
                visibleItems.delete(idx);
            });

            // 添加进入可见范围且已加载的条目
            var fragment = document.createDocumentFragment();
            for (var i = startIdx; i < endIdx; i++) {
                if (!images[i]) continue;
                if (visibleItems.has(i)) continue;
                var existing = document.getElementById('item-' + i);
                if (existing) {
                    visibleItems.set(i, images[i].id);
                    continue;
                }
                fragment.appendChild(createItem(i));
                visibleItems.set(i, images[i].id);
            }
            if (fragment.childNodes.length > 0) {
                masonryEl.appendChild(fragment);
            }
        }).catch(function () {
            // 分页失败已提示；过期渲染直接丢弃
        });
    }

    function getActiveImageCount() {
        return Math.max(0, listTotal - deletedCount);
    }

    function findImageIndexById(id) {
        for (var i = 0; i < images.length; i++) {
            if (images[i] && images[i].id === id) return i;
        }
        return -1;
    }

    function applyDeletedOverlay(item) {
        if (!item || item.querySelector('.masonry-item-deleted')) return;
        var cover = document.createElement('div');
        cover.className = 'masonry-item-deleted';
        cover.setAttribute('aria-hidden', 'true');
        var label = document.createElement('span');
        label.className = 'masonry-item-deleted-label';
        label.textContent = '已删除';
        cover.appendChild(label);
        item.appendChild(cover);
    }

    function markImageDeleted(id) {
        var deleteIdx = findImageIndexById(id);
        if (deleteIdx < 0) return;
        if (images[deleteIdx].deleted) return;
        images[deleteIdx].deleted = true;
        deletedCount += 1;

        if (currentViewerId === id) {
            closeViewer();
        }

        var item = document.querySelector('[data-id="' + id + '"]');
        if (item) {
            item.classList.add('is-deleted');
            var actions = item.querySelector('.masonry-item-actions');
            if (actions) {
                actions.classList.remove('visible');
                actions.style.transform = '';
                actions.style.display = 'none';
            }
            applyDeletedOverlay(item);
        }

        browseCount.textContent = getActiveImageCount() + ' 张';
    }

    function createItem(index) {
        var img = images[index];
        var item = document.createElement('div');
        item.className = 'masonry-item';
        item.id = 'item-' + index;
        item.dataset.id = img.id;
        item.dataset.filename = img.filename;
        item.style.top = getItemTop(index) + 'px';

        // 已删除的条目：保留会话内 tombstone，高度/位置不变，仅展示遮罩
        if (img.deleted) {
            var keptHeight = itemHeights[index] || ESTIMATED_HEIGHT;
            itemHeights[index] = keptHeight;
            item.style.height = keptHeight + 'px';
            item.classList.add('is-deleted');

            var placeholder = document.createElement('div');
            placeholder.className = 'masonry-item-placeholder';
            item.appendChild(placeholder);

            var deletedInfo = document.createElement('div');
            deletedInfo.className = 'masonry-item-info';
            deletedInfo.textContent = formatInfoText(img);
            item.appendChild(deletedInfo);

            applyDeletedOverlay(item);
            return item;
        }

        // 重建时沿用已测得高度，避免滚回可视区时先缩回估算高度
        var keptHeight = itemHeights[index] || ESTIMATED_HEIGHT;
        itemHeights[index] = keptHeight;
        item.style.height = keptHeight + 'px';

        var imgEl = document.createElement('img');
        // 懒加载：先不设src，通过 IntersectionObserver + fetch 触发
        imgEl.dataset.lazySrc = withDirCacheKey(
            API_BASE + '/api/thumbnail/' + img.id + '?w=' + waterfallDisplayWidthPx()
        );
        imgEl.dataset.index = index;
        imgEl.dataset.imageId = img.id;
        imgEl.alt = img.filename;
        imgEl.addEventListener('load', function () {
            this.classList.add('loaded');
        });
        imgEl.addEventListener('error', function () {
            this.classList.add('loaded');
            this.style.display = 'none';
        });

        // 信息栏：文件名 · 大小 · 分辨率
        var infoEl = document.createElement('div');
        infoEl.className = 'masonry-item-info';
        infoEl.textContent = formatInfoText(img);

        var actions = document.createElement('div');
        actions.className = 'masonry-item-actions';
        var deleteBtn = document.createElement('button');
        deleteBtn.className = 'btn-delete-item';
        deleteBtn.innerHTML = '&#128465;';
        deleteBtn.addEventListener('click', function (e) {
            e.stopPropagation();
            if (images[index] && images[index].deleted) return;
            openDeleteModal(img.id, img.filename);
            actions.classList.remove('visible');
        });
        actions.appendChild(deleteBtn);

        item.appendChild(imgEl);
        item.appendChild(infoEl);
        item.appendChild(actions);

        // 注册懒加载
        lazyObserver.observe(imgEl);

        var lastTap = 0;
        imgEl.addEventListener('click', function (e) {
            if (images[index] && images[index].deleted) return;
            var now = Date.now();
            if (now - lastTap < 300) { e.preventDefault(); openViewer(img.id); }
            lastTap = now;
        });

        setupSwipe(item, actions, index);
        return item;
    }

    // ============================
    // 左划删除（document 上仅挂一次委托监听，避免每条目泄漏）
    // ============================
    document.addEventListener('touchstart', function (e) {
        var openActions = document.querySelectorAll('.masonry-item-actions.visible');
        for (var i = 0; i < openActions.length; i++) {
            var actions = openActions[i];
            var item = actions.closest('.masonry-item');
            if (item && !item.contains(e.target)) {
                actions.classList.remove('visible');
                actions.style.transform = '';
            }
        }
    }, { passive: true });

    function setupSwipe(item, actions, index) {
        var startX = 0, currentX = 0, isSwiping = false, threshold = 60;
        item.addEventListener('touchstart', function (e) {
            if (images[index] && images[index].deleted) return;
            startX = e.touches[0].clientX; currentX = 0; isSwiping = true;
        }, { passive: true });
        item.addEventListener('touchmove', function (e) {
            if (!isSwiping || (images[index] && images[index].deleted)) return;
            var diff = startX - e.touches[0].clientX;
            if (diff > 0) { currentX = Math.min(diff, 80); actions.style.transform = 'translateX(' + (80 - currentX) + 'px)'; }
        }, { passive: true });
        item.addEventListener('touchend', function () {
            if (images[index] && images[index].deleted) {
                isSwiping = false;
                currentX = 0;
                actions.classList.remove('visible');
                actions.style.transform = '';
                return;
            }
            isSwiping = false;
            if (currentX > threshold) { actions.classList.add('visible'); actions.style.transform = ''; }
            else { actions.classList.remove('visible'); actions.style.transform = ''; }
            currentX = 0;
        });
    }

    // ============================
    // 删除图片（前端 soft-delete：保留槽位，避免瀑布流重排）
    // ============================
    function openDeleteModal(id, filename) {
        var idx = findImageIndexById(id);
        if (idx >= 0 && images[idx].deleted) {
            showToast('该图片已删除');
            return;
        }
        pendingDeleteId = id;
        deleteFilename.textContent = filename;
        deleteModal.style.display = 'flex';
    }
    function closeDeleteModal() { pendingDeleteId = null; deleteModal.style.display = 'none'; }

    function confirmDelete() {
        if (!pendingDeleteId) return;
        var id = pendingDeleteId;
        closeDeleteModal();
        api('DELETE', '/api/images/' + id)
            .then(function () {
                showToast('已删除');
                // 后端已硬删除；前端保留 tombstone，布局高度/位置不变
                markImageDeleted(id);
            })
            .catch(function (e) { showToast('删除失败: ' + e.message); });
    }

    // ============================
    // 原图查看器 + 双指缩放 + 同组浏览
    // ============================
    var pinchState = { scale: 1, lastScale: 1, startX: 0, startY: 0, posX: 0, posY: 0, lastPosX: 0, lastPosY: 0, isPinching: false, initialDistance: 0 };
    var viewerOpen = false;
    var isZoomedToMax = false;
    var currentViewerId = null;
    var viewerState = { usingOriginal: false, loadGen: 0 };
    var groupState = { active: false, members: [], currentIndex: 0, prefix: '', loading: false };

    function viewerPreviewUrl(imageId) {
        return withDirCacheKey(API_BASE + '/api/viewer/' + encodeURIComponent(imageId));
    }
    function viewerOriginalUrl(imageId) {
        return withDirCacheKey(API_BASE + '/api/original/' + encodeURIComponent(imageId));
    }
    function prefetchViewerPreview(imageId) {
        if (!imageId) return;
        var img = new Image();
        img.src = viewerPreviewUrl(imageId);
    }
    function prefetchAdjacentGroupPreviews() {
        if (!groupState.active) return;
        var i = groupState.currentIndex;
        if (i > 0) prefetchViewerPreview(groupState.members[i - 1].id);
        if (i < groupState.members.length - 1) prefetchViewerPreview(groupState.members[i + 1].id);
    }
    function setViewerImage(imageId, opts) {
        opts = opts || {};
        currentViewerId = imageId;
        viewerState.loadGen += 1;
        viewerState.usingOriginal = !!opts.original;
        viewerImage.classList.remove('viewer-ready', 'viewer-error');
        viewerImage.src = opts.original ? viewerOriginalUrl(imageId) : viewerPreviewUrl(imageId);
        if (groupState.active) prefetchAdjacentGroupPreviews();
    }
    function ensureOriginalForZoom() {
        if (viewerState.usingOriginal || !currentViewerId) return;
        viewerState.usingOriginal = true;
        var gen = viewerState.loadGen;
        var url = viewerOriginalUrl(currentViewerId);
        var img = new Image();
        img.onload = function () {
            if (gen !== viewerState.loadGen) return;
            viewerImage.src = url;
            showToast('已加载原图', 1200);
        };
        img.src = url;
    }

    var groupThumbObserver = new IntersectionObserver(function (entries) {
        entries.forEach(function (entry) {
            if (!entry.isIntersecting) return;
            var imgEl = entry.target;
            var url = imgEl.dataset.lazySrc;
            if (!url) return;
            delete imgEl.dataset.lazySrc;
            groupThumbObserver.unobserve(imgEl);
            imgEl.src = url;
        });
    }, { root: groupFilmstrip, rootMargin: '40px', threshold: 0 });

    function clearFilmstrip() {
        if (!groupFilmstrip) return;
        var thumbs = groupFilmstrip.querySelectorAll('img');
        for (var i = 0; i < thumbs.length; i++) {
            groupThumbObserver.unobserve(thumbs[i]);
        }
        groupFilmstrip.innerHTML = '';
    }

    function resetGroupState() {
        groupState.active = false;
        groupState.members = [];
        groupState.currentIndex = 0;
        groupState.prefix = '';
        groupState.loading = false;
        if (btnViewerGroup) btnViewerGroup.classList.remove('active', 'loading');
        if (groupPanel) groupPanel.style.display = 'none';
        clearFilmstrip();
        if (groupPanelTitle) groupPanelTitle.textContent = '';
        var viewerModalEl = $('#viewer-modal');
        if (viewerModalEl) viewerModalEl.classList.remove('group-open');
    }

    function closeGroupPanel() {
        groupState.active = false;
        if (btnViewerGroup) btnViewerGroup.classList.remove('active');
        if (groupPanel) groupPanel.style.display = 'none';
        var viewerModalEl = $('#viewer-modal');
        if (viewerModalEl) viewerModalEl.classList.remove('group-open');
    }

    function openGroupPanel(data) {
        groupState.active = true;
        groupState.members = data.members;
        groupState.currentIndex = data.current_index;
        groupState.prefix = data.prefix;
        groupPanelTitle.textContent = '同组 ' + data.total + ' 张 · ' + data.prefix;
        if (btnViewerGroup) btnViewerGroup.classList.add('active');
        groupPanel.style.display = 'flex';
        $('#viewer-modal').classList.add('group-open');
        renderFilmstrip();
        prefetchAdjacentGroupPreviews();
    }

    function renderFilmstrip() {
        clearFilmstrip();
        groupState.members.forEach(function (member, idx) {
            var thumb = document.createElement('div');
            thumb.className = 'group-thumb' + (idx === groupState.currentIndex ? ' active' : '');
            thumb.dataset.index = idx;
            var imgEl = document.createElement('img');
            imgEl.alt = member.filename;
            imgEl.dataset.lazySrc = withDirCacheKey(
                API_BASE + '/api/filmstrip/' + encodeURIComponent(member.id)
            );
            imgEl.addEventListener('load', function () { this.classList.add('loaded'); });
            thumb.appendChild(imgEl);
            thumb.addEventListener('click', function () {
                switchGroupImage(parseInt(this.dataset.index, 10));
            });
            groupFilmstrip.appendChild(thumb);
            groupThumbObserver.observe(imgEl);
        });
        scrollFilmstripToCurrent();
    }

    function scrollFilmstripToCurrent() {
        var active = groupFilmstrip.querySelector('.group-thumb.active');
        if (active) active.scrollIntoView({ behavior: 'smooth', inline: 'center', block: 'nearest' });
    }

    function updateFilmstripHighlight() {
        var thumbs = groupFilmstrip.querySelectorAll('.group-thumb');
        thumbs.forEach(function (thumb, idx) {
            thumb.classList.toggle('active', idx === groupState.currentIndex);
        });
        scrollFilmstripToCurrent();
    }

    function switchGroupImage(index) {
        if (!groupState.active || index < 0 || index >= groupState.members.length) return;
        if (index === groupState.currentIndex) return;
        groupState.currentIndex = index;
        resetPinchZoom();
        setViewerImage(groupState.members[index].id);
        updateFilmstripHighlight();
    }

    function toggleGroupPanel() {
        if (groupState.loading) {
            showToast('正在加载，请稍候');
            return;
        }
        if (!currentViewerId) {
            showToast('无法获取当前图片 ID');
            return;
        }
        var viewerIdx = findImageIndexById(currentViewerId);
        if (viewerIdx >= 0 && images[viewerIdx].deleted) {
            showToast('该图片已删除');
            return;
        }
        if (groupState.active) {
            closeGroupPanel();
            return;
        }
        showToast('正在查找同组…', 1200);
        groupState.loading = true;
        if (btnViewerGroup) btnViewerGroup.classList.add('loading');
        var url = API_BASE + '/api/images/' + encodeURIComponent(currentViewerId) + '/group';
        fetch(url)
            .then(function (res) {
                return res.json().then(function (data) {
                    if (!res.ok) throw new Error(data.detail || '请求失败');
                    return data;
                });
            })
            .then(function (data) {
                if (data.total <= 1) {
                    showToast('未找到同组（前缀: ' + (data.prefix || '(空)') + '）');
                    return;
                }
                openGroupPanel(data);
            })
            .catch(function (e) {
                showToast('加载同组失败: ' + e.message);
            })
            .finally(function () {
                groupState.loading = false;
                if (btnViewerGroup) btnViewerGroup.classList.remove('loading');
            });
    }

    function bindGroupButton() {
        if (!btnViewerGroup) {
            showToast('同组功能未加载，请强制刷新页面');
            return;
        }
        var lastTap = 0;
        function onGroupTap(e) {
            e.preventDefault();
            e.stopPropagation();
            var now = Date.now();
            if (now - lastTap < 350) return;
            lastTap = now;
            toggleGroupPanel();
        }
        btnViewerGroup.addEventListener('click', onGroupTap);
        btnViewerGroup.addEventListener('touchend', onGroupTap, { passive: false });
    }

    function openViewer(imageId) {
        var idx = findImageIndexById(imageId);
        if (idx >= 0 && images[idx].deleted) {
            showToast('该图片已删除');
            return;
        }
        resetGroupState();
        isZoomedToMax = false;
        setViewerImage(imageId);
        viewerModal.style.display = 'flex';
        viewerOpen = true;
        history.pushState({ viewer: true }, '', '#viewer');
    }

    function closeViewer() {
        resetGroupState();
        currentViewerId = null;
        viewerState.usingOriginal = false;
        viewerState.loadGen += 1;
        viewerModal.style.display = 'none';
        viewerImage.src = '';
        viewerImage.style.transform = '';
        viewerImage.classList.remove('viewer-ready', 'viewer-error');
        resetPinchZoom();
        if (viewerOpen) {
            viewerOpen = false;
            if (history.state && history.state.viewer) {
                history.back();
            }
        }
    }

    window.addEventListener('popstate', function (e) {
        if (viewerOpen) {
            e.preventDefault();
            viewerOpen = false;
            resetGroupState();
            currentViewerId = null;
            viewerState.usingOriginal = false;
            viewerState.loadGen += 1;
            viewerModal.style.display = 'none';
            viewerImage.src = '';
            viewerImage.style.transform = '';
            viewerImage.classList.remove('viewer-ready', 'viewer-error');
            resetPinchZoom();
        }
    });
    viewerImage.addEventListener('load', function () {
        viewerImage.classList.remove('viewer-error');
        viewerImage.classList.add('viewer-ready');
    });
    viewerImage.addEventListener('error', function () {
        if (!viewerOpen || !currentViewerId) return;
        if (!viewerImage.getAttribute('src')) return;
        viewerImage.classList.add('viewer-error');
        viewerImage.classList.add('viewer-ready');
        showToast('图片加载失败');
    });
    function resetPinchZoom() { pinchState.scale = 1; pinchState.lastScale = 1; pinchState.posX = 0; pinchState.posY = 0; pinchState.lastPosX = 0; pinchState.lastPosY = 0; isZoomedToMax = false; }
    function getDistance(t1, t2) { var dx = t1.clientX - t2.clientX, dy = t1.clientY - t2.clientY; return Math.sqrt(dx * dx + dy * dy); }
    function applyTransform() { viewerImage.style.transform = 'translate(' + pinchState.posX + 'px,' + pinchState.posY + 'px) scale(' + pinchState.scale + ')'; }

    var viewerContainer = $('#viewer-container');

    var MAX_SCALE = 5;

    // 缩放时以指定点为原点调整平移，使该点视觉上不动
    // cx/cy: 容器坐标系中希望保持不动的点
    function zoomAtPoint(cx, cy, newScale) {
        var ratio = newScale / pinchState.scale;
        pinchState.posX = cx - ratio * (cx - pinchState.posX);
        pinchState.posY = cy - ratio * (cy - pinchState.posY);
        pinchState.scale = newScale;
        if (newScale > 1.05) ensureOriginalForZoom();
    }

    // 双击：以图片中心为原点放大到上限 / 回到适应屏幕
    var viewerLastTap = 0;

    viewerContainer.addEventListener('click', function (e) {
        var now = Date.now();
        if (now - viewerLastTap < 300) {
            e.preventDefault();
            if (isZoomedToMax || pinchState.scale > 1) {
                resetPinchZoom();
                applyTransform();
            } else {
                // 适应屏幕 → 放大到上限，以图片中心为原点
                ensureOriginalForZoom();
                var containerRect = viewerContainer.getBoundingClientRect();
                var imgRect = viewerImage.getBoundingClientRect();
                var cx = imgRect.left + imgRect.width / 2 - containerRect.left;
                var cy = imgRect.top + imgRect.height / 2 - containerRect.top;
                zoomAtPoint(cx, cy, MAX_SCALE);
                pinchState.lastScale = pinchState.scale;
                pinchState.lastPosX = pinchState.posX;
                pinchState.lastPosY = pinchState.posY;
                isZoomedToMax = true;
                applyTransform();
            }
        }
        viewerLastTap = now;
    });

    // 记录双指中心，用于缩放原点计算
    var pinchCenterX = 0;
    var pinchCenterY = 0;

    // 同组左右滑动
    var groupSwipeStartX = 0;
    var groupSwipeCurrentX = 0;
    var groupSwipeActive = false;
    var GROUP_SWIPE_THRESHOLD = 50;

    viewerContainer.addEventListener('touchstart', function (e) {
        if (e.touches.length === 2) {
            e.preventDefault();
            groupSwipeActive = false;
            pinchState.isPinching = true;
            pinchState.initialDistance = getDistance(e.touches[0], e.touches[1]);
            pinchState.lastScale = pinchState.scale;
            var rect = viewerContainer.getBoundingClientRect();
            pinchCenterX = (e.touches[0].clientX + e.touches[1].clientX) / 2 - rect.left;
            pinchCenterY = (e.touches[0].clientY + e.touches[1].clientY) / 2 - rect.top;
            pinchState.lastPosX = pinchState.posX;
            pinchState.lastPosY = pinchState.posY;
        } else if (e.touches.length === 1) {
            if (groupState.active && pinchState.scale <= 1 && !pinchState.isPinching) {
                groupSwipeStartX = e.touches[0].clientX;
                groupSwipeCurrentX = 0;
                groupSwipeActive = true;
            }
            pinchState.startX = e.touches[0].clientX - pinchState.lastPosX;
            pinchState.startY = e.touches[0].clientY - pinchState.lastPosY;
        }
    }, { passive: false });
    viewerContainer.addEventListener('touchmove', function (e) {
        if (e.touches.length === 2 && pinchState.isPinching) {
            e.preventDefault();
            groupSwipeActive = false;
            var d = getDistance(e.touches[0], e.touches[1]);
            var newScale = Math.max(0.5, Math.min(pinchState.lastScale * (d / pinchState.initialDistance), MAX_SCALE));
            pinchState.scale = pinchState.lastScale;
            pinchState.posX = pinchState.lastPosX;
            pinchState.posY = pinchState.lastPosY;
            zoomAtPoint(pinchCenterX, pinchCenterY, newScale);
            applyTransform();
        } else if (e.touches.length === 1 && groupSwipeActive && groupState.active && pinchState.scale <= 1) {
            groupSwipeCurrentX = e.touches[0].clientX - groupSwipeStartX;
        } else if (e.touches.length === 1 && !pinchState.isPinching && pinchState.scale > 1) {
            e.preventDefault();
            pinchState.posX = e.touches[0].clientX - pinchState.startX;
            pinchState.posY = e.touches[0].clientY - pinchState.startY;
            applyTransform();
        }
    }, { passive: false });
    viewerContainer.addEventListener('touchend', function (e) {
        if (groupSwipeActive && groupState.active && pinchState.scale <= 1 && !pinchState.isPinching) {
            if (groupSwipeCurrentX < -GROUP_SWIPE_THRESHOLD && groupState.currentIndex < groupState.members.length - 1) {
                switchGroupImage(groupState.currentIndex + 1);
            } else if (groupSwipeCurrentX > GROUP_SWIPE_THRESHOLD && groupState.currentIndex > 0) {
                switchGroupImage(groupState.currentIndex - 1);
            }
        }
        groupSwipeActive = false;
        groupSwipeCurrentX = 0;
        if (pinchState.isPinching) {
            pinchState.isPinching = false;
            if (pinchState.scale < 1.1) {
                resetPinchZoom();
            } else {
                isZoomedToMax = false;
            }
        }
        pinchState.lastPosX = pinchState.posX;
        pinchState.lastPosY = pinchState.posY;
        if (e.touches.length === 1) {
            pinchState.startX = e.touches[0].clientX - pinchState.lastPosX;
            pinchState.startY = e.touches[0].clientY - pinchState.lastPosY;
        }
        applyTransform();
    });

    // ============================
    // 事件绑定
    // ============================
    if (modeRandomToggle) {
        modeRandomToggle.addEventListener('change', saveModePreference);
    }
    loadModePreference();
    $('#btn-select-dir').addEventListener('click', openDirModal);
    $('#btn-modal-close').addEventListener('click', closeDirModal);
    dirModal.querySelector('.modal-overlay').addEventListener('click', closeDirModal);
    $('#btn-goto').addEventListener('click', function () { var p = dirPathInput.value.trim(); if (p) loadDirs(p); });
    dirPathInput.addEventListener('keydown', function (e) { if (e.key === 'Enter') { var p = dirPathInput.value.trim(); if (p) loadDirs(p); } });
    btnSelectCurrent.addEventListener('click', function () { if (currentDirPath) { closeDirModal(); selectDirectory(currentDirPath); } });
    $('#btn-back').addEventListener('click', function () { switchScreen(welcomeScreen); renderHistory(); });
    btnClearHistory.addEventListener('click', clearHistory);
    renderHistory();
    $('#btn-delete-cancel').addEventListener('click', closeDeleteModal);
    $('#btn-delete-confirm').addEventListener('click', confirmDelete);
    deleteModal.querySelector('.modal-overlay').addEventListener('click', closeDeleteModal);
    $('#btn-viewer-close').addEventListener('click', closeViewer);
    bindGroupButton();
    if (btnGroupCollapse) btnGroupCollapse.addEventListener('click', closeGroupPanel);
    masonryScroll.addEventListener('scroll', onScroll);
})();
