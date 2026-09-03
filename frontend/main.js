/* ─────────────────────────────────────────────────────────────
   main.js — Video Assistant landing page
   Handles: mobile menu, stat count-up
───────────────────────────────────────────────────────────── */

/* ── Mobile menu ─────────────────────────────────────────── */
(function () {
  const burger  = document.getElementById('burgerBtn');
  const overlay = document.getElementById('mobileOverlay');
  const menu    = document.getElementById('mobileMenu');
  const mobileLinks = menu ? menu.querySelectorAll('.mobile-link, .mobile-signin') : [];

  if (!burger || !overlay || !menu) return;

  function openMenu() {
    burger.setAttribute('aria-expanded', 'true');
    overlay.hidden = false;
    menu.hidden    = false;
    document.body.classList.add('menu-open');
    // Trap focus: first link
    const first = menu.querySelector('a, button');
    if (first) first.focus();
  }

  function closeMenu() {
    burger.setAttribute('aria-expanded', 'false');
    overlay.hidden = true;
    menu.hidden    = true;
    document.body.classList.remove('menu-open');
    burger.focus();
  }

  function toggleMenu() {
    const isOpen = burger.getAttribute('aria-expanded') === 'true';
    isOpen ? closeMenu() : openMenu();
  }

  burger.addEventListener('click', toggleMenu);
  overlay.addEventListener('click', closeMenu);

  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && burger.getAttribute('aria-expanded') === 'true') {
      closeMenu();
    }
  });

  mobileLinks.forEach((link) => {
    link.addEventListener('click', () => {
      closeMenu();
    });
  });

  // Close on resize back to desktop
  window.addEventListener('resize', () => {
    if (window.innerWidth > 720 && burger.getAttribute('aria-expanded') === 'true') {
      closeMenu();
    }
  });
})();


/* ── Stat count-up ───────────────────────────────────────── */
(function () {
  const statEls = document.querySelectorAll('.stat-value[data-target]');
  if (!statEls.length) return;

  // easeOutCubic
  function easeOutCubic(t) {
    return 1 - Math.pow(1 - t, 3);
  }

  function animateStat(el) {
    const target   = parseFloat(el.dataset.target);
    const suffix   = el.dataset.suffix   || '';
    const decimals = parseInt(el.dataset.decimals, 10) || 0;
    const duration = parseInt(el.dataset.duration, 10) || 1500;
    const delay    = parseInt(el.dataset.delay,    10) || 0;

    setTimeout(() => {
      const start = performance.now();

      function tick(now) {
        const elapsed  = now - start;
        const progress = Math.min(elapsed / duration, 1);
        const eased    = easeOutCubic(progress);
        const value    = eased * target;

        el.textContent = value.toFixed(decimals) + suffix;

        if (progress < 1) {
          requestAnimationFrame(tick);
        } else {
          el.textContent = target.toFixed(decimals) + suffix;
        }
      }

      requestAnimationFrame(tick);
    }, delay);
  }

  // Fire once via IntersectionObserver (threshold 0.25)
  if ('IntersectionObserver' in window) {
    const io = new IntersectionObserver(
      (entries, observer) => {
        entries.forEach((entry) => {
          if (entry.isIntersecting) {
            animateStat(entry.target);
            observer.unobserve(entry.target);
          }
        });
      },
      { threshold: 0.25 }
    );

    statEls.forEach((el) => io.observe(el));
  } else {
    // Fallback for browsers without IO
    statEls.forEach((el) => animateStat(el));
  }
})();


/* ── Reduced motion: skip count-up ──────────────────────── */
(function () {
  const prefersReduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  if (!prefersReduced) return;

  document.querySelectorAll('.stat-value[data-target]').forEach((el) => {
    const target   = parseFloat(el.dataset.target);
    const suffix   = el.dataset.suffix   || '';
    const decimals = parseInt(el.dataset.decimals, 10) || 0;
    el.textContent = target.toFixed(decimals) + suffix;
  });
})();


// --- Contact Modal & Video Autoplay Fallback ---
document.addEventListener('DOMContentLoaded', () => {
  // Force video play for browsers that suspend autoplay
  const bgVideo = document.querySelector('.bg-video');
  if (bgVideo) {
    bgVideo.muted = true;
    bgVideo.play().catch(e => {
      console.log('Autoplay prevented by browser, waiting for interaction', e);
      // Fallback: try playing on first click anywhere
      document.body.addEventListener('click', () => {
        bgVideo.play();
      }, { once: true });
    });
  }

  // Modal logic
  const modal = document.getElementById('contactModal');
  const contactLinks = [document.getElementById('contactLink'), document.getElementById('mobileContactLink')];
  const closeBtn = document.getElementById('contactClose');
  const form = document.getElementById('contactForm');
  const statusMsg = document.getElementById('contactStatus');
  const submitBtn = document.getElementById('contactSubmit');

  contactLinks.forEach(link => {
    if(link) {
      link.addEventListener('click', (e) => {
        e.preventDefault();
        modal.removeAttribute('hidden');
        if(!mobileMenu.hidden) {
          mobileMenu.hidden = true;
          mobileOverlay.hidden = true;
          burgerBtn.classList.remove('active');
          burgerBtn.setAttribute('aria-expanded', 'false');
        }
      });
    }
  });

  if(closeBtn) {
    closeBtn.addEventListener('click', () => {
      modal.setAttribute('hidden', '');
      statusMsg.textContent = '';
      form.reset();
    });
  }

  // Form submission simulation
  if(form) {
    form.addEventListener('submit', (e) => {
      e.preventDefault();
      
      const name = document.getElementById('contactName').value;
      const email = document.getElementById('contactEmail').value;
      const msg = document.getElementById('contactMessage').value;
      
      submitBtn.disabled = true;
      submitBtn.textContent = 'Sending...';
      statusMsg.style.color = 'var(--text-secondary)';
      statusMsg.textContent = 'Connecting to server...';

      // Simulate network request
      setTimeout(() => {
        submitBtn.disabled = false;
        submitBtn.textContent = 'Send Message';
        
        if (msg.trim().length < 5) {
          statusMsg.style.color = '#ff4d4d';
          statusMsg.textContent = 'Error: Message is too short.';
        } else if (!email.includes('@')) {
          statusMsg.style.color = '#ff4d4d';
          statusMsg.textContent = 'Error: Invalid email format.';
        } else {
          statusMsg.style.color = '#33cc66';
          statusMsg.textContent = 'Success! Your message has been sent.';
          form.reset();
          
          // Auto close after 3s
          setTimeout(() => {
            modal.setAttribute('hidden', '');
            statusMsg.textContent = '';
          }, 3000);
        }
      }, 1500);
    });
  }
});
