/* The persistent player: podcast.persistent_player in site.yaml.
 *
 * An episode that keeps playing while the listener moves around the site. A
 * normal link loads a new document, and a new document stops every sound the
 * old one made, so this does two things:
 *
 *   1. It owns the one <audio> that plays, in a bar fixed to the bottom of the
 *      window (the dock). Episode pages and list entries hand playback to it
 *      rather than playing themselves (see podcast.js).
 *   2. While that audio is PLAYING, a click on a link within the site fetches
 *      the next page and swaps its content in, leaving the dock where it is.
 *      This is the only time it intercepts anything: with nothing playing,
 *      every link is an ordinary page load, so the cost of getting something
 *      wrong here is limited to the minutes someone is listening.
 *
 * Progressive enhancement throughout. Without JavaScript, or in a browser
 * without fetch/history/DOMParser, the site is the ordinary site and the page's
 * own <audio controls> plays. Any failure during a swap - a network error, a
 * page that is not shaped like this site's pages - falls back to loading the
 * page normally. The position is kept in sessionStorage, so even then the dock
 * comes back, paused where it was: a browser will not resume audio on a new
 * page without a fresh click.
 *
 * A site script (theme.script) that sets things up on page load should also
 * listen for `engine:pageswap` on document, which fires after every swap with
 * the new content as event.detail.root.
 */
(function () {
    'use strict';

    if (!window.fetch || !window.DOMParser || !window.AbortController ||
        !(window.history && history.pushState)) return;

    var STORE = 'engine-player-dock';
    var german = /^de\b/i.test(document.documentElement.lang || '');
    var T = german ? {
        region: 'Player', play: 'Abspielen', pause: 'Pause',
        back: '15 Sekunden zurück', fwd: '30 Sekunden vor', seek: 'Position in der Folge',
        speed: 'Wiedergabegeschwindigkeit', close: 'Player schließen', cue: 'Abspielen: '
    } : {
        region: 'Player', play: 'Play', pause: 'Pause',
        back: 'Back 15 seconds', fwd: 'Forward 30 seconds', seek: 'Seek within the episode',
        speed: 'Playback speed', close: 'Close player', cue: 'Play: '
    };
    var SPEEDS = [1, 1.25, 1.5, 2];
    var PLAY_ICON = '<svg class="icon-play" width="18" height="18" viewBox="0 0 24 24" ' +
        'fill="currentColor" aria-hidden="true"><path d="M7 4l14 8-14 8z"/></svg>';
    var PAUSE_ICON = '<svg class="icon-pause" width="18" height="18" viewBox="0 0 24 24" ' +
        'fill="currentColor" aria-hidden="true" hidden><path d="M7 4h4v16H7zM14 4h4v16h-4z"/></svg>';

    var current = null;          // {src, title, href, cover, duration}
    var pageController = new AbortController();

    // --- The dock -----------------------------------------------------------

    var dock = document.createElement('div');
    dock.className = 'player-dock';
    dock.setAttribute('role', 'region');
    dock.setAttribute('aria-label', T.region);
    dock.hidden = true;
    dock.innerHTML =
        '<a class="dock-art" tabindex="-1" aria-hidden="true"><img alt=""></a>' +
        '<div class="dock-main">' +
        '<a class="dock-title"></a>' +
        '<div class="dock-bar">' +
        '<button type="button" class="dock-back" aria-label="' + T.back + '">−15</button>' +
        '<button type="button" class="dock-play" aria-label="' + T.play + '">' +
        PLAY_ICON + PAUSE_ICON + '</button>' +
        '<button type="button" class="dock-fwd" aria-label="' + T.fwd + '">+30</button>' +
        '<div class="dock-progress" role="slider" tabindex="0" aria-label="' + T.seek + '" ' +
        'aria-valuemin="0" aria-valuemax="100" aria-valuenow="0"><span class="bar"></span></div>' +
        '<span class="dock-time">0:00</span>' +
        '<button type="button" class="dock-speed" aria-label="' + T.speed + '">1×</button>' +
        '</div>' +
        '</div>' +
        '<button type="button" class="dock-close" aria-label="' + T.close + '">×</button>' +
        '<p class="dock-announce" aria-live="polite"></p>';
    var audio = document.createElement('audio');
    audio.preload = 'metadata';
    dock.appendChild(audio);

    var ui = {
        art: dock.querySelector('.dock-art'),
        img: dock.querySelector('.dock-art img'),
        title: dock.querySelector('.dock-title'),
        play: dock.querySelector('.dock-play'),
        back: dock.querySelector('.dock-back'),
        fwd: dock.querySelector('.dock-fwd'),
        track: dock.querySelector('.dock-progress'),
        bar: dock.querySelector('.dock-progress .bar'),
        time: dock.querySelector('.dock-time'),
        speed: dock.querySelector('.dock-speed'),
        close: dock.querySelector('.dock-close'),
        announce: dock.querySelector('.dock-announce')
    };

    function fmt(seconds) {
        if (!isFinite(seconds)) return '--:--';
        var s = Math.floor(seconds % 60);
        var m = Math.floor(seconds / 60) % 60;
        var h = Math.floor(seconds / 3600);
        var mm = (h && m < 10 ? '0' : '') + m;
        return (h ? h + ':' : '') + mm + ':' + (s < 10 ? '0' : '') + s;
    }

    function absolute(src) {
        try { return new URL(src, location.href).href; } catch (e) { return src; }
    }

    function show(el, visible) {
        if (visible) el.removeAttribute('hidden');
        else el.setAttribute('hidden', '');
    }

    function paint() {
        var d = audio.duration;
        var pct = d ? (audio.currentTime / d) * 100 : 0;
        ui.bar.style.width = pct + '%';
        ui.track.setAttribute('aria-valuenow', Math.round(pct));
        ui.time.textContent = fmt(audio.currentTime) + ' / ' +
            (isFinite(d) ? fmt(d) : (current && current.duration) || '--:--');
    }

    function paintPlaying() {
        var playing = !audio.paused;
        show(ui.play.querySelector('.icon-play'), !playing);
        show(ui.play.querySelector('.icon-pause'), playing);
        ui.play.setAttribute('aria-label', playing ? T.pause : T.play);
        dock.classList.toggle('is-playing', playing);
        // Every list entry for this episode shows that it is the one playing.
        document.querySelectorAll('[data-dock-src]').forEach(function (el) {
            var mine = current && absolute(el.getAttribute('data-dock-src')) === current.src;
            el.classList.toggle('is-playing', !!(mine && playing));
            var cue = el.querySelector('.dock-cue') ||
                (el.tagName === 'BUTTON' ? el : null);
            if (cue) cue.setAttribute('aria-pressed', mine && playing ? 'true' : 'false');
        });
    }

    function save() {
        if (!current) return;
        try {
            sessionStorage.setItem(STORE, JSON.stringify({
                src: current.src, title: current.title, href: current.href,
                cover: current.cover, duration: current.duration,
                time: audio.currentTime || 0, rate: audio.playbackRate || 1
            }));
        } catch (e) {}
    }

    function mediaSession() {
        if (!('mediaSession' in navigator) || !current || !window.MediaMetadata) return;
        var show = document.querySelector('meta[property="og:site_name"]');
        try {
            navigator.mediaSession.metadata = new MediaMetadata({
                title: current.title,
                artist: show ? show.getAttribute('content') : '',
                artwork: current.cover ? [{ src: absolute(current.cover) }] : []
            });
            navigator.mediaSession.setActionHandler('seekbackward', function () { skip(-15); });
            navigator.mediaSession.setActionHandler('seekforward', function () { skip(30); });
        } catch (e) {}
    }

    function load(info, autoplay, startAt) {
        var src = absolute(info.src);
        if (!current || current.src !== src) {
            current = {
                src: src, title: info.title || '', href: info.href || '',
                cover: info.cover || '', duration: info.duration || ''
            };
            audio.src = src;
            if (startAt) {
                audio.addEventListener('loadedmetadata', function once() {
                    audio.currentTime = Math.min(startAt, audio.duration || startAt);
                }, { once: true });
            }
            ui.title.textContent = current.title;
            ui.title.href = current.href || '#';
            ui.art.href = current.href || '#';
            if (current.cover) {
                ui.img.src = current.cover;
                ui.art.hidden = false;
            } else {
                ui.art.hidden = true;
            }
            mediaSession();
        }
        dock.hidden = false;
        document.body.classList.add('has-player-dock');
        paint();
        if (autoplay) {
            var p = audio.play();
            if (p && p.catch) p.catch(function () { paintPlaying(); });
        }
        save();
    }

    function toggle(info) {
        if (current && current.src === absolute(info.src) && !audio.paused) {
            audio.pause();
        } else {
            load(info, true);
        }
    }

    function skip(seconds) {
        var d = audio.duration || 0;
        audio.currentTime = Math.max(0, Math.min(d || Infinity, audio.currentTime + seconds));
    }

    function close() {
        audio.pause();
        audio.removeAttribute('src');
        audio.load();
        current = null;
        dock.hidden = true;
        document.body.classList.remove('has-player-dock');
        try { sessionStorage.removeItem(STORE); } catch (e) {}
        paintPlaying();
    }

    ui.play.addEventListener('click', function () {
        if (!current) return;
        if (audio.paused) {
            var p = audio.play();
            if (p && p.catch) p.catch(function () { paintPlaying(); });
        } else {
            audio.pause();
        }
    });
    ui.back.addEventListener('click', function () { skip(-15); });
    ui.fwd.addEventListener('click', function () { skip(30); });
    ui.close.addEventListener('click', close);
    ui.speed.addEventListener('click', function () {
        var next = SPEEDS[(SPEEDS.indexOf(audio.playbackRate) + 1) % SPEEDS.length] || 1;
        // Both: a new episode's load() resets playbackRate to the default.
        audio.defaultPlaybackRate = audio.playbackRate = next;
        ui.speed.textContent = String(next).replace('.', german ? ',' : '.') + '×';
        save();
    });

    function seekTo(clientX) {
        var box = ui.track.getBoundingClientRect();
        var ratio = Math.min(1, Math.max(0, (clientX - box.left) / box.width));
        if (audio.duration) audio.currentTime = ratio * audio.duration;
    }
    ui.track.addEventListener('pointerdown', function (e) {
        if (e.button && e.button !== 0) return;
        e.preventDefault();
        ui.track.classList.add('is-scrubbing');
        try { ui.track.setPointerCapture(e.pointerId); } catch (err) {}
        seekTo(e.clientX);
    });
    ui.track.addEventListener('pointermove', function (e) {
        if (ui.track.classList.contains('is-scrubbing')) seekTo(e.clientX);
    });
    function endScrub(e) {
        if (!ui.track.classList.contains('is-scrubbing')) return;
        ui.track.classList.remove('is-scrubbing');
        try { ui.track.releasePointerCapture(e.pointerId); } catch (err) {}
    }
    ui.track.addEventListener('pointerup', endScrub);
    ui.track.addEventListener('pointercancel', endScrub);
    ui.track.addEventListener('keydown', function (e) {
        if (e.key === 'ArrowRight') skip(15);
        else if (e.key === 'ArrowLeft') skip(-15);
        else if (e.key === 'Home') audio.currentTime = 0;
        else if (e.key === 'End') audio.currentTime = audio.duration || 0;
        else return;
        e.preventDefault();
    });

    var lastSave = 0;
    audio.addEventListener('timeupdate', function () {
        paint();
        var now = Date.now();
        if (now - lastSave > 2000) { lastSave = now; save(); }
    });
    audio.addEventListener('loadedmetadata', paint);
    audio.addEventListener('play', paintPlaying);
    audio.addEventListener('pause', function () { paintPlaying(); save(); });
    audio.addEventListener('ended', paintPlaying);
    window.addEventListener('pagehide', save);

    // --- Playing straight from a list ----------------------------------------
    //
    // Episode rows and contact-sheet frames carry data-dock-* attributes (the
    // build emits them only on a site with the dock). Each gets a play button
    // of its own, next to - never inside - the link to the episode page.

    // An element marked data-dock-play (the tray's Listen link) is itself the
    // control: it is a link to the episode page, and plays in place instead.
    function enhanceCues(root) {
        root.querySelectorAll('[data-dock-src]').forEach(function (el) {
            if (el.querySelector('.dock-cue') || el.hasAttribute('data-dock-bound')) return;
            var info = {
                src: el.getAttribute('data-dock-src'),
                title: el.getAttribute('data-dock-title') || '',
                href: el.getAttribute('data-dock-href') || '',
                cover: el.getAttribute('data-dock-cover') || '',
                duration: el.getAttribute('data-dock-duration') || ''
            };
            if (el.hasAttribute('data-dock-play')) {
                el.setAttribute('data-dock-bound', '');
                el.addEventListener('click', function (e) {
                    if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
                    e.preventDefault();
                    toggle(info);
                });
                return;
            }
            var cue = document.createElement('button');
            cue.type = 'button';
            cue.className = 'dock-cue';
            cue.setAttribute('aria-label', T.cue + info.title);
            cue.setAttribute('aria-pressed', 'false');
            cue.innerHTML = PLAY_ICON.replace('class="icon-play"', 'class="icon-play" focusable="false"');
            cue.addEventListener('click', function (e) {
                e.preventDefault();
                e.stopPropagation();
                toggle(info);
            });
            el.appendChild(cue);
        });
        paintPlaying();
    }

    // --- Moving between pages without stopping -------------------------------

    var navToken = 0;
    var shown = location.pathname + location.search;

    function eligible(a, e) {
        if (e.defaultPrevented || e.button !== 0 ||
            e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return false;
        if (audio.paused || !current) return false;          // nothing to keep alive
        if ((a.target && a.target !== '_self') || a.hasAttribute('download')) return false;
        if (a.closest('[data-no-dock]')) return false;
        var url;
        try { url = new URL(a.href, location.href); } catch (err) { return false; }
        if (url.origin !== location.origin) return false;
        // Pages only. Feeds, audio, Markdown copies and JSON load as they always do.
        if (!/(\/|\.html)$/.test(url.pathname) || /^\/embed\//.test(url.pathname)) return false;
        // A link to a spot on this same page is the browser's job.
        if (url.pathname + url.search === shown && url.hash) return false;
        return url;
    }

    function rerunScripts(root) {
        // Scripts inside swapped-in markup do not run on their own (the
        // subscribe button's are the case that matters); recreating them does.
        root.querySelectorAll('script').forEach(function (old) {
            var s = document.createElement('script');
            for (var i = 0; i < old.attributes.length; i++) {
                s.setAttribute(old.attributes[i].name, old.attributes[i].value);
            }
            s.textContent = old.textContent;
            old.replaceWith(s);
        });
    }

    function swapIn(doc, url, push, scrollY) {
        var fresh = doc.querySelector('body > .container');
        var here = document.querySelector('body > .container');
        if (!fresh || !here) return false;

        pageController.abort();
        pageController = new AbortController();

        if (push) {
            try {
                history.replaceState(Object.assign({}, history.state, { dock: true, scroll: window.scrollY }), '');
            } catch (e) {}
            history.pushState({ dock: true, scroll: 0 }, '', url);
        }
        shown = location.pathname + location.search;

        document.title = doc.title;
        var description = doc.querySelector('meta[name="description"]');
        var ours = document.querySelector('meta[name="description"]');
        if (description && ours) ours.setAttribute('content', description.getAttribute('content'));

        var adopted = document.importNode(fresh, true);
        here.replaceWith(adopted);
        rerunScripts(adopted);

        // The comments renderer is page-level and runs once per load; a page
        // that carries a thread gets a fresh copy run against its own button.
        document.querySelectorAll('script[data-dock-page-script]').forEach(function (s) { s.remove(); });
        var comments = doc.querySelector('script[src^="/comments.js"]');
        if (comments) {
            var s = document.createElement('script');
            s.src = comments.getAttribute('src');
            s.setAttribute('data-dock-page-script', '');
            document.body.appendChild(s);
        }

        // An open phone menu would otherwise stay open over the new page.
        document.querySelectorAll('header input[type="checkbox"]').forEach(function (c) { c.checked = false; });

        if (window.EnginePlayer) window.EnginePlayer.init(adopted);
        enhanceCues(adopted);
        document.dispatchEvent(new CustomEvent('engine:pageswap', { detail: { root: adopted, url: url } }));

        var hash = new URL(url, location.href).hash;
        var target = hash && document.getElementById(decodeURIComponent(hash.slice(1)));
        if (target) target.scrollIntoView();
        else window.scrollTo(0, scrollY || 0);

        // A screen reader hears that the page changed, and the keyboard starts
        // from the new content rather than from a link that no longer exists.
        adopted.setAttribute('tabindex', '-1');
        try { adopted.focus({ preventScroll: true }); } catch (e) {}
        ui.announce.textContent = doc.title;
        return true;
    }

    function navigate(url, push, scrollY) {
        var token = ++navToken;
        fetch(url, { credentials: 'same-origin', headers: { Accept: 'text/html' } })
            .then(function (res) {
                var type = res.headers.get('content-type') || '';
                if (!res.ok || type.indexOf('text/html') === -1) throw new Error('not a page');
                return res.text().then(function (text) { return { text: text, url: res.url || url }; });
            })
            .then(function (page) {
                if (token !== navToken) return;              // a later click won
                var doc = new DOMParser().parseFromString(page.text, 'text/html');
                // A redirect lands on its target's URL, hash kept.
                var landed = page.url + (new URL(url, location.href).hash || '');
                if (!swapIn(doc, landed, push, scrollY)) throw new Error('unexpected page');
            })
            .catch(function () {
                if (token !== navToken) return;
                save();
                if (push) location.href = url;
                else location.reload();
            });
    }

    document.addEventListener('click', function (e) {
        var a = e.target.closest && e.target.closest('a[href]');
        if (!a) return;
        var url = eligible(a, e);
        if (!url) return;
        e.preventDefault();
        navigate(url.href, true, 0);
    });

    window.addEventListener('popstate', function (e) {
        if (location.pathname + location.search === shown) return;   // a hash change
        if (!e.state || !e.state.dock) { location.reload(); return; }
        navigate(location.href, false, e.state.scroll || 0);
    });

    // --- Start ----------------------------------------------------------------

    document.body.appendChild(dock);
    try {
        var saved = JSON.parse(sessionStorage.getItem(STORE) || 'null');
        if (saved && saved.src) {
            load(saved, false, saved.time || 0);
            if (saved.rate && SPEEDS.indexOf(saved.rate) !== -1) {
                audio.defaultPlaybackRate = audio.playbackRate = saved.rate;
                ui.speed.textContent = String(saved.rate).replace('.', german ? ',' : '.') + '×';
            }
        }
    } catch (e) {}
    enhanceCues(document);

    window.PlayerDock = {
        audio: audio,
        isCurrent: function (src) { return !!current && current.src === absolute(src); },
        load: load,
        toggle: toggle,
        pageSignal: function () { return pageController.signal; }
    };
}());
