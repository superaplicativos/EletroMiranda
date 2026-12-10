/* ============================================
   ELETRO MIRANDA - JAVASCRIPT PRINCIPAL
   ============================================ */

const EletroMiranda = {
  catalog: null,
  basePath: '',

  // Inicializar
  async init() {
    this.detectBasePath();
    await this.loadCatalog();
    this.setupHeader();
    this.setupSearchForm();
    this.highlightActiveNav();
  },

  // Detectar caminho base (para GitHub Pages subpath)
  detectBasePath() {
    const path = window.location.pathname;
    // GitHub Pages costuma ter /repo-name/ na URL
    const match = path.match(/^(\/[^/]+)\//);
    if (match && match[1] !== '/css' && match[1] !== '/js' && match[1] !== '/data' && match[1] !== '/assets') {
      this.basePath = match[1];
    }
  },

  // URL helper (resolve caminhos relativos)
  url(path) {
    if (path.startsWith('http') || path.startsWith('//')) return path;
    if (path.startsWith('assets/')) {
      return (this.basePath ? this.basePath : '') + '/' + path;
    }
    return (this.basePath ? this.basePath : '') + (path.startsWith('/') ? path : '/' + path);
  },

  // Carregar catálogo JSON
  async loadCatalog() {
    try {
      const response = await fetch(this.url('data/catalog.json'), { cache: 'no-cache' });
      if (!response.ok) throw new Error('HTTP ' + response.status);
      const text = await response.text();
      // Detectar marcadores de conflito de merge (que quebram o JSON)
      if (text.includes('<<<<<<<') || text.includes('=======') || text.includes('>>>>>>>')) {
        console.error('catalog.json contem marcadores de conflito de merge - arquivo corrompido');
        this.showError('Catálogo temporariamente indisponível. Atualização em manutenção. Tente novamente em alguns minutos.');
        return null;
      }
      this.catalog = JSON.parse(text);
      // Validar estrutura mínima
      if (!this.catalog || !Array.isArray(this.catalog.products) || !Array.isArray(this.catalog.categories)) {
        throw new Error('Estrutura do catálogo inválida');
      }
      return this.catalog;
    } catch (e) {
      console.error('Erro ao carregar catálogo:', e);
      // Tentar caminho alternativo sem base path
      try {
        const response = await fetch('data/catalog.json', { cache: 'no-cache' });
        const text = await response.text();
        if (text.includes('<<<<<<<') || text.includes('=======') || text.includes('>>>>>>>')) {
          this.showError('Catálogo temporariamente indisponível. Atualização em manutenção.');
          return null;
        }
        this.catalog = JSON.parse(text);
        if (!this.catalog || !Array.isArray(this.catalog.products)) {
          throw new Error('Estrutura inválida');
        }
        return this.catalog;
      } catch (e2) {
        console.error('Erro fatal:', e2);
        this.showError('Não foi possível carregar os produtos. Tente novamente em alguns instantes.');
        return null;
      }
    }
  },

  // Mostrar mensagem de erro amigável no lugar dos produtos
  showError(message) {
    const grids = document.querySelectorAll('.products-grid, #featuredProducts, #catalogGrid, #searchResults, #priceDropsGrid, #relatedProducts');
    grids.forEach(grid => {
      if (grid) {
        grid.innerHTML = `
          <div class="empty-state" style="grid-column: 1 / -1;">
            <div class="icon">
              <svg width="48" height="48" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round">
                <circle cx="12" cy="12" r="10"></circle>
                <line x1="12" y1="8" x2="12" y2="12"></line>
                <line x1="12" y1="16" x2="12.01" y2="16"></line>
              </svg>
            </div>
            <h3>Atualização em manutenção</h3>
            <p>${message}</p>
            <button class="btn btn-primary" onclick="location.reload()">Tentar novamente</button>
          </div>
        `;
      }
    });
  },

  // Formatar preço BRL
  formatPrice(value) {
    return 'R$ ' + value.toFixed(2).replace('.', ',');
  },

  // Calcular desconto percentual
  calcDiscount(original, current) {
    if (!original || original <= current) return 0;
    return Math.round(((original - current) / original) * 100);
  },

  // Gerar estrelas HTML
  renderStars(rating) {
    const full = Math.floor(rating);
    const half = rating % 1 >= 0.5;
    let html = '';
    for (let i = 0; i < 5; i++) {
      if (i < full) html += '\u2605';
      else if (i === full && half) html += '\u2605';
      else html += '\u2606';
    }
    return html;
  },

  // Buscar produto por ID
  getProduct(id) {
    if (!this.catalog) return null;
    return this.catalog.products.find(p => p.id === id);
  },

  // Filtrar por categoria
  getProductsByCategory(categoryId) {
    if (!this.catalog) return [];
    return this.catalog.products.filter(p => p.category === categoryId);
  },

  // Buscar produtos
  searchProducts(query) {
    if (!this.catalog) return [];
    const q = query.toLowerCase().trim();
    if (!q) return this.catalog.products;
    return this.catalog.products.filter(p => {
      return (
        p.title.toLowerCase().includes(q) ||
        p.brand.toLowerCase().includes(q) ||
        p.model.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q) ||
        p.category_label.toLowerCase().includes(q)
      );
    });
  },

  // Renderizar card de produto
  renderProductCard(product) {
    const discount = this.calcDiscount(product.original_price, product.price);
    const stars = this.renderStars(product.rating || 4.8);
    const lowestBadge = product.is_lowest_30d
      ? `<span style="position:absolute;bottom:8px;left:8px;background:#00a859;color:#fff;font-size:11px;font-weight:700;padding:3px 8px;border-radius:999px;z-index:2;">Menor Preço 30d</span>`
      : '';
    const voltTag = product.voltage
      ? `<span style="background:#eff6ff;color:#1e40af;font-size:11px;padding:2px 7px;border-radius:6px;border:1px solid #bfdbfe;font-weight:600;">⚡ ${this.escapeHtml(product.voltage)}</span>`
      : '';
    const procelTag = product.procel
      ? `<span style="background:#ecfdf5;color:#047857;border:1px solid #a7f3d0;font-weight:600;font-size:11px;padding:2px 7px;border-radius:6px;">🌿 ${this.escapeHtml(product.procel)}</span>`
      : '';

    return `
      <article class="product-card" data-product-id="${product.id}">
        <a href="${this.url('produto.html?id=' + encodeURIComponent(product.id))}" class="product-card-image" style="position:relative;">
          ${discount > 0 ? `<span class="product-card-badge">-${discount}%</span>` : ''}
          ${product.free_shipping ? `<span class="product-card-freeship">FRETE GRÁTIS</span>` : ''}
          ${lowestBadge}
          <img src="${this.url(product.image)}" alt="${this.escapeHtml(product.title)}" loading="lazy" onerror="this.src='${this.url('assets/img/logo-eletromiranda.png')}'">
        </a>
        <div class="product-card-info">
          <div class="product-card-brand">${this.escapeHtml(product.brand)}</div>
          <a href="${this.url('produto.html?id=' + encodeURIComponent(product.id))}">
            <h3 class="product-card-title">${this.escapeHtml(product.title)}</h3>
          </a>
          <div style="display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 8px;">
            ${voltTag}
            ${procelTag}
          </div>
          <div class="product-card-rating">
            <span class="stars">${stars}</span>
            <span>${(product.rating || 4.8).toFixed(1)}</span>
            <span>(${(product.reviews || 100).toLocaleString('pt-BR')})</span>
          </div>
          <div class="product-card-price">
            ${discount > 0 ? `<span class="product-card-original-price">${this.formatPrice(product.original_price)}</span>` : ''}
            <span class="product-card-current-price">${this.formatPrice(product.price)}</span>
            <div class="product-card-installment">${this.escapeHtml(product.installment || '')}</div>
          </div>
          <div class="product-card-actions">
            <a href="${this.url('produto.html?id=' + encodeURIComponent(product.id))}" class="btn btn-outline btn-sm">Ver</a>
            <a href="${product.affiliate_url}" target="_blank" rel="nofollow sponsored noopener" class="btn btn-primary btn-sm">Comprar</a>
          </div>
        </div>
      </article>
    `;
  },

    // Escape HTML
  escapeHtml(text) {
    if (typeof text !== 'string') return String(text);
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  },

  // Configurar header (menu mobile, busca)
  setupHeader() {
    const menuToggle = document.querySelector('.menu-toggle');
    const headerNav = document.querySelector('.header-nav');
    if (menuToggle && headerNav) {
      menuToggle.addEventListener('click', () => {
        menuToggle.classList.toggle('active');
        headerNav.classList.toggle('active');
      });
    }
  },

  // Configurar formulário de busca
  setupSearchForm() {
    const searchInputs = document.querySelectorAll('.header-search input');
    searchInputs.forEach(input => {
      input.addEventListener('keypress', (e) => {
        if (e.key === 'Enter') {
          e.preventDefault();
          const q = input.value.trim();
          if (q) {
            window.location.href = this.url('busca.html?q=' + encodeURIComponent(q));
          }
        }
      });
    });
  },

  // Destacar link ativo no menu
  highlightActiveNav() {
    const path = window.location.pathname.split('/').pop() || 'index.html';
    document.querySelectorAll('.header-nav a').forEach(link => {
      const href = link.getAttribute('href');
      if (href === path || (path === '' && href === 'index.html')) {
        link.classList.add('active');
      }
    });
  },

  // Helper: pegar query param
  getQueryParam(name) {
    const params = new URLSearchParams(window.location.search);
    return params.get(name);
  },
};

// Auto-inicializar quando DOM estiver pronto
document.addEventListener('DOMContentLoaded', () => {
  EletroMiranda.init();
});

// Disponibilizar globalmente
window.EletroMiranda = EletroMiranda;
