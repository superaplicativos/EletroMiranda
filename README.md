# EletroMiranda - Site E-commerce de Afiliados

Site de e-commerce da EletroMiranda, empresa de venda de eletrodomésticos e eletrônicos
via programa de afiliados do Mercado Livre.

## Estrutura

```
/
├── index.html          # Página inicial com banner e produtos em destaque
├── catalogo.html       # Catálogo com filtros por categoria, marca e preço
├── produto.html        # Página individual de produto (?id=...)
├── busca.html          # Resultados de busca (?q=...)
├── sobre.html          # Página institucional (sobre, como funciona, afiliados)
├── 404.html            # Página de erro
├── css/styles.css      # Estilos (tema dark com acentos laranja)
├── js/app.js           # JavaScript principal (catálogo, busca, renderização)
├── data/catalog.json   # Catálogo de produtos (8 geladeiras)
└── assets/img/
    ├── logo-eletromiranda.png        # Logo da marca
    └── produtos/                     # Imagens dos produtos (3 por produto)
```

## Como funciona

O site é totalmente estático (HTML/CSS/JS) e pode ser hospedado em qualquer serviço
de hospedagem estática como GitHub Pages, Netlify, Vercel, etc.

Os produtos são carregados dinamicamente a partir do arquivo `data/catalog.json`.
Para adicionar novos produtos, basta editar esse arquivo seguindo a estrutura
já existente.

Todos os botões "Comprar" redirecionam para os links de afiliado do Mercado Livre
configurados no campo `affiliate_url` de cada produto.

## Como adicionar novos produtos

Edite o arquivo `data/catalog.json` e adicione um novo objeto no array `products`:

```json
{
  "id": "produto-unico-id",
  "brand": "Marca",
  "model": "Modelo",
  "title": "Título do Produto",
  "category": "geladeiras",
  "category_label": "Geladeiras",
  "color": "Inox",
  "capacity_l": 385,
  "type": "Duplex",
  "price": 2639.00,
  "original_price": 3199.00,
  "installment": "10x de R$ 263,90 sem juros",
  "pix_price": 2507.05,
  "rating": 4.8,
  "reviews": 5234,
  "sold": "Mais de 5 mil vendidos",
  "free_shipping": true,
  "warranty": "12 meses",
  "affiliate_url": "https://meli.la/SEU_LINK_AFILIADO",
  "image_filenames": ["produto-1.jpg", "produto-2.jpg", "produto-3.jpg"],
  "images": ["assets/img/produtos/produto-1.jpg", "assets/img/produtos/produto-2.jpg", "assets/img/produtos/produto-3.jpg"],
  "image": "assets/img/produtos/produto-1.jpg",
  "highlights": ["Recurso 1", "Recurso 2"],
  "specs": [["Especificação", "Valor"]],
  "description": "Descrição do produto..."
}
```

Não esqueça de:
1. Adicionar as imagens do produto em `assets/img/produtos/`
2. Atualizar o contador `count` da categoria correspondente em `categories`

## Hospedagem no GitHub Pages

1. Faça push deste repositório para o GitHub
2. Vá em Settings > Pages
3. Em "Source", selecione a branch `main` e a pasta `/` (root)
4. Salve e aguarde alguns minutos
5. O site estará disponível em `https://superaplicativos.github.io/EletroMiranda/`

## Tecnologias

- HTML5 semântico
- CSS3 com variáveis e grid/flexbox
- JavaScript vanilla (sem frameworks)
- Fontes: Inter e Poppins (Google Fonts)
- 100% responsivo (mobile, tablet, desktop)

## Licença

Propriedade da EletroMiranda. Todos os direitos reservados.
