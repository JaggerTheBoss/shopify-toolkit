/**
 * AI-powered predictive search for GotTheLook.
 * Replaces Shopify's default predictive search with semantic vector search.
 * Falls back to Shopify search if AI API is unavailable.
 */
class AiPredictiveSearch extends HTMLElement {
  constructor() {
    super();
    this.selectors = {
      searchQuery: '[data-query]',
      searchMessage: '[data-message]',
      input: '[data-search-input]',
      submit: 'button[type="submit"]',
      loading: '[data-spinner]',
      clear: '[data-clear-search]',
      popularSearchItems: ['[data-ps-item]'],
      moreResultIcon: '[data-more-result-icon]',
    };
    this.container = document.querySelector('[data-search-popup]');
    this.domNodes = queryDomNodes(this.selectors, this.container);
    this.cachedResults = {};
    this.input = this.querySelector('input[type="search"]');
    this.predictiveSearchResults = this.querySelector('[data-predictive-search]');
    this.popularSearches = this.querySelector('[data-popular-searches]');
    this.searchCount = this.querySelector('[data-search-count]');
    this.apiUrl = this.dataset.aiSearchUrl || '';
    this.setupEventListeners();
  }

  setupEventListeners() {
    const { clear } = this.domNodes;
    this.querySelector('form.m-search-form').addEventListener('submit', this.onFormSubmit.bind(this));
    this.input.addEventListener('input', debounce((e) => { this.onChange(e); }, 300).bind(this));
    clear.addEventListener('click', this.onClearSearch.bind(this));
  }

  getQuery() { return this.input.value.trim(); }

  onChange() {
    const q = this.getQuery();
    q.length ? this.getSearchResults(q) : this.close(true);
  }

  onFormSubmit(e) {
    if (!this.getQuery().length || this.querySelector('[aria-selected="true"] a')) {
      e.preventDefault();
    }
  }

  onClearSearch(e) {
    e.preventDefault();
    this.input.value = '';
    this.onChange();
  }

  getSearchResults(query) {
    const cacheKey = query.replace(' ', '-').toLowerCase();
    this.toggleSpinnerLoading(true);
    this.toggleClearSearch(false);

    if (this.cachedResults[cacheKey]) {
      return this.renderSearchResults(this.cachedResults[cacheKey]);
    }

    if (this.apiUrl) {
      this.fetchAiResults(query, cacheKey);
    } else {
      this.fetchShopifyResults(query, cacheKey);
    }
  }

  fetchAiResults(query, cacheKey) {
    const url = `${this.apiUrl}/search?q=${encodeURIComponent(query)}&limit=12`;
    fetch(url, { mode: 'cors' })
      .then(r => {
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then(data => {
        const html = this.renderProductCards(data.products);
        this.cachedResults[cacheKey] = html;
        this.renderSearchResults(html);
      })
      .catch(() => {
        // Fallback to Shopify search if AI API fails
        this.fetchShopifyResults(query, cacheKey);
      });
  }

  fetchShopifyResults(query, cacheKey) {
    const searchByTag = this.dataset.searchByTag === 'true';
    const searchByBody = this.dataset.searchByBody === 'true';
    const unavailable = this.dataset.unavailableProductsOption;
    let fields = 'title,product_type,vendor,variants.sku,variants.title';
    if (searchByTag) fields += ',tag';
    if (searchByBody) fields += ',body';

    const url = `${window.MinimogSettings.routes.predictive_search_url}?q=${encodeURIComponent(query)}&resources[type]=product&resources[options][unavailable_products]=${unavailable}&resources[options][fields]=${fields}&section_id=predictive-search`;

    fetch(url)
      .then(r => {
        if (!r.ok) throw new Error(r.status);
        return r.text();
      })
      .then(text => {
        const html = new DOMParser().parseFromString(text, 'text/html')
          .querySelector('#shopify-section-predictive-search').innerHTML;
        this.cachedResults[cacheKey] = html;
        this.renderSearchResults(html);
      })
      .catch(() => { this.close(); });
  }

  renderProductCards(products) {
    if (!products || !products.length) return '<div data-search-items-wrapper class="m-search-result m:flex m:flex-wrap"></div>';

    const cards = products.map(p => {
      const imgHtml = p.image_url
        ? `<img src="${p.image_url}&width=300" alt="${this.escapeHtml(p.title)}" loading="lazy" width="300">`
        : '<svg class="m-placeholder-svg" viewBox="0 0 525 525"><rect width="525" height="525" fill="#f5f5f5"/></svg>';

      const priceHtml = p.compare_at_price && parseFloat(p.compare_at_price) > parseFloat(p.price)
        ? `<span class="m-product-price--sale">$${parseFloat(p.price).toFixed(2)}</span> <s class="m-product-price--compare">$${parseFloat(p.compare_at_price).toFixed(2)}</s>`
        : `<span>$${parseFloat(p.price).toFixed(2)}</span>`;

      return `
        <div class="m-search-item m:w-1/2 sm:m:w-4/12 lg:m:w-3/12 xl:m:w-2/12">
          <a href="${p.url}" class="m:flex m:flex-col">
            <div class="m-search-item--image">${imgHtml}</div>
            <div class="m-search-item--content">
              <p class="m-search-item--title m:font-medium">${this.escapeHtml(p.title)}</p>
              <div class="m-search-item--price">${priceHtml}</div>
            </div>
          </a>
        </div>`;
    }).join('');

    return `
      <div data-search-items-wrapper class="m-search-result m:flex m:flex-wrap">${cards}</div>
      <div class="m-search-result--more m:flex m:justify-center">
        <button form="m-form-search" class="m-button m-button--primary m-search-button">View all results</button>
      </div>`;
  }

  escapeHtml(str) {
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
  }

  renderSearchResults(html) {
    this.predictiveSearchResults.innerHTML = html;
    this.setAttribute('results', true);
    const wrapper = this.querySelector('[data-search-items-wrapper]');
    const hasResults = wrapper && wrapper.childElementCount > 0;
    this.renderSearchQueryAndMessage(hasResults);
    this.toggleSpinnerLoading(false);
    this.toggleClearSearch(true);
    this.open();
  }

  renderSearchQueryAndMessage(hasResults) {
    const { input, searchQuery, searchMessage, moreResultIcon } = this.domNodes;
    const q = input.value;
    const { resultsTitle } = searchMessage.dataset;
    searchQuery.textContent = q;
    if (hasResults) {
      searchMessage.textContent = resultsTitle;
      this.predictiveSearchResults.classList.remove('m:hidden');
      moreResultIcon.classList.add('m:hidden');
    } else {
      searchMessage.textContent = searchMessage.dataset.resultsTitle;
      moreResultIcon.classList.remove('m:hidden');
      this.predictiveSearchResults.classList.add('m:hidden');
    }
  }

  toggleSpinnerLoading(show) {
    const { loading, submit } = this.domNodes;
    submit.style.visibility = show ? 'hidden' : 'visible';
    loading.style.visibility = show ? 'visible' : 'hidden';
  }

  toggleClearSearch(show) {
    const { clear } = this.domNodes;
    clear.style.visibility = show ? 'visible' : 'hidden';
  }

  open() {
    this.setAttribute('open', true);
    this.input.setAttribute('aria-expanded', true);
    this.isOpen = true;
    if (this.popularSearches) this.popularSearches.classList.add('m:hidden');
    this.searchCount.classList.remove('m:hidden');
  }

  close(clear = false) {
    if (clear) {
      this.input.value = '';
      this.removeAttribute('results');
      this.toggleClearSearch(false);
    }
    this.removeAttribute('open');
    this.predictiveSearchResults.classList.add('m:hidden');
    if (this.popularSearches) this.popularSearches.classList.remove('m:hidden');
    this.searchCount.classList.add('m:hidden');
  }
}

customElements.define('predictive-search', AiPredictiveSearch);
