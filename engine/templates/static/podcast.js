/* Episode player: the control the engine emits for a post that links audio.
 *
 * Progressive enhancement, the same bargain the rest of the theme makes: the
 * markup ships a real <audio controls> element, and this script only takes over
 * once it has successfully replaced it. With the script blocked, missing, or
 * broken, the page is still an audio page with working browser controls - which
 * matters more here than anywhere else on the site, because an episode page
 * whose player does not work has no content at all.
 */
(function () {
    'use strict';

    // The header's Subscribe link. Its href is the feed, so it works with no
    // JavaScript at all and keeps working if the Podlove widget fails to load.
    // But Podlove's own handler opens its app chooser WITHOUT cancelling the
    // click, so when the widget is present both happen: the popup opens and the
    // browser navigates away to the raw XML underneath it.
    //
    // The check happens at click time rather than at load: this file is
    // deferred and Podlove binds on DOMContentLoaded, so at load time its
    // instances do not exist yet. If they never appear - script blocked,
    // offline, CDN of one's own broken - nothing is cancelled and the link
    // still does the useful thing.
    document.querySelectorAll('.subscribe-link').forEach(function (link) {
        link.addEventListener('click', function (event) {
            if (window.subscribeButtons) event.preventDefault();
        });
    });

    function show(el, visible) {
        if (!el) return;
        if (visible) el.removeAttribute('hidden');
        else el.setAttribute('hidden', '');
    }

    function fmt(seconds) {
        if (!isFinite(seconds)) return '--:--';
        var s = Math.floor(seconds % 60);
        var m = Math.floor(seconds / 60) % 60;
        var h = Math.floor(seconds / 3600);
        var mm = (h && m < 10 ? '0' : '') + m;
        return (h ? h + ':' : '') + mm + ':' + (s < 10 ? '0' : '') + s;
    }

    // With podcast.persistent_player, player-dock.js (loaded just before this
    // file) owns the one <audio> that plays, so playback survives moving
    // between pages. A card then drives the dock instead of its own element,
    // and shows progress only while the dock is playing this card's episode.
    // Without the dock - every other site, and the embed player - `dock` is
    // undefined and everything below is the card driving its own <audio>.
    function initCard(card) {
        if (card.getAttribute('data-player-ready')) return;
        var own = card.querySelector('audio');
        var play = card.querySelector('.episode-play');
        var label = card.querySelector('.episode-play .t');
        var track = card.querySelector('.episode-progress');
        var bar = card.querySelector('.episode-progress .bar');
        var elapsed = card.querySelector('.episode-elapsed');
        if (!own || !play || !track) return;
        card.setAttribute('data-player-ready', '1');

        var dock = window.PlayerDock;
        var audio = dock ? dock.audio : own;
        var src = own.getAttribute('src') ? new URL(own.getAttribute('src'), location.href).href : '';
        // Listeners on the dock's <audio> outlive this card when the page is
        // swapped; the dock aborts this signal on every swap, which removes them.
        var opts = dock ? { signal: dock.pageSignal() } : undefined;
        function mine() { return !dock || dock.isCurrent(src); }
        function info() {
            var img = card.querySelector('.episode-player-head img');
            var name = card.querySelector('.episode-name');
            return {
                src: src,
                title: name ? name.textContent : document.title,
                href: location.pathname,
                cover: img ? img.getAttribute('src') : '',
                duration: stated
            };
        }

        // Only now is the native control redundant. Removing the attribute
        // before this point would leave a player-less page if anything above
        // threw.
        own.removeAttribute('controls');
        own.style.display = 'none';
        card.querySelector('.episode-controls').hidden = false;

        // The duration in the markup is the feed's, which is what lets the page
        // show a length before any audio is fetched. Once metadata arrives the
        // real one wins, since a feed's duration is often rounded or wrong.
        var stated = play.getAttribute('data-duration') || '';
        if (label && stated) label.textContent = stated;

        function paint() {
            // A card whose episode is not the one in the dock shows its own
            // length and no progress, rather than another episode's position.
            var source = mine() ? audio : own;
            var d = source.duration;
            var t = mine() ? audio.currentTime : 0;
            var pct = d ? (t / d) * 100 : 0;
            bar.style.width = pct + '%';
            track.setAttribute('aria-valuenow', Math.round(pct));
            if (elapsed) {
                elapsed.textContent = fmt(t) + ' / ' + fmt(d);
            }
        }

        function setPlayingState(playing) {
            play.setAttribute('aria-pressed', playing ? 'true' : 'false');
            // setAttribute, not `.hidden = `. `hidden` is an IDL attribute of
            // HTMLElement and these are SVG elements, so assigning the property
            // sets a meaningless JS expando and never touches the attribute the
            // stylesheet matches on. The icons then never swap - the button
            // shows whatever the markup shipped, forever.
            show(play.querySelector('.icon-play'), !playing);
            show(play.querySelector('.icon-pause'), playing);
            if (label) {
                label.textContent = playing ? fmt(audio.currentTime) : (stated || fmt(audio.duration));
            }
        }

        play.addEventListener('click', function () {
            if (dock) {
                dock.toggle(info());
                return;
            }
            if (audio.paused) {
                // A play() rejection is normal, not exceptional: autoplay
                // policies and a still-loading source both land here, and the
                // button must not get stuck showing a pause icon for audio that
                // never started.
                var p = audio.play();
                if (p && p.catch) p.catch(function () { setPlayingState(false); });
            } else {
                audio.pause();
            }
        });

        audio.addEventListener('play', function () { setPlayingState(mine()); }, opts);
        audio.addEventListener('pause', function () { setPlayingState(false); }, opts);
        audio.addEventListener('ended', function () { setPlayingState(false); }, opts);
        audio.addEventListener('emptied', function () {
            // The dock moved on to another episode: this card is idle again.
            if (!mine()) { setPlayingState(false); paint(); }
        }, opts);
        audio.addEventListener('timeupdate', function () {
            if (!mine()) return;
            paint();
            if (label && !audio.paused) label.textContent = fmt(audio.currentTime);
        }, opts);
        own.addEventListener('loadedmetadata', function () {
            // The real duration replaces the feed's now that we have it. Doing
            // this only here, rather than up front, is what lets the page show a
            // length before any audio is fetched.
            if (isFinite(own.duration)) stated = fmt(own.duration);
            if (label && (audio.paused || !mine())) label.textContent = stated;
            paint();
        });

        function seekTo(clientX) {
            var box = track.getBoundingClientRect();
            var ratio = Math.min(1, Math.max(0, (clientX - box.left) / box.width));
            if (dock && !mine()) {
                // Seeking an episode the dock is not playing starts it there.
                dock.load(info(), false);
            }
            if (audio.duration) audio.currentTime = ratio * audio.duration;
            else if (own.duration) {
                var target = ratio * own.duration;
                audio.addEventListener('loadedmetadata', function once() {
                    audio.currentTime = target;
                }, { once: true });
            }
        }

        // Click to jump, drag to scrub. Pointer events rather than mouse ones so
        // a touchscreen gets the same behaviour, and setPointerCapture so a drag
        // that wanders off the bar - which every drag does - keeps scrubbing
        // instead of stopping the moment the pointer leaves.
        track.addEventListener('pointerdown', function (e) {
            if (e.button && e.button !== 0) return;
            e.preventDefault();
            track.classList.add('is-scrubbing');
            try { track.setPointerCapture(e.pointerId); } catch (err) {}
            seekTo(e.clientX);
        });
        track.addEventListener('pointermove', function (e) {
            if (!track.classList.contains('is-scrubbing')) return;
            seekTo(e.clientX);
        });
        function endScrub(e) {
            if (!track.classList.contains('is-scrubbing')) return;
            track.classList.remove('is-scrubbing');
            try { track.releasePointerCapture(e.pointerId); } catch (err) {}
        }
        track.addEventListener('pointerup', endScrub);
        track.addEventListener('pointercancel', endScrub);
        track.addEventListener('keydown', function (e) {
            var duration = audio.duration || 0;
            var step = e.key === 'ArrowRight' ? 15 : e.key === 'ArrowLeft' ? -15 : 0;
            if (e.key === 'Home') { audio.currentTime = 0; e.preventDefault(); return; }
            if (e.key === 'End') { audio.currentTime = duration; e.preventDefault(); return; }
            if (!step) return;
            e.preventDefault();
            if (!mine()) return;
            audio.currentTime = Math.max(0, Math.min(duration, audio.currentTime + step));
        });

        // Opening the page of the episode that is already playing in the dock
        // shows it playing, not a fresh play button.
        if (dock) setPlayingState(mine() && !audio.paused);
        paint();
    }

    function init(root) {
        (root || document).querySelectorAll('.episode-player').forEach(initCard);
    }

    // The dock calls this after it swaps a page in.
    window.EnginePlayer = { init: init };
    init(document);
}());
