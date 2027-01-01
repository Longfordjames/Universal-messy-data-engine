<picture>
  <source media="(max-width: 650px)" srcset="docs/media/github-card-mobile.png">
  <img src="docs/media/github-card.png" width="100%" alt="Messy Data Generator turns CSV and JSON into synthetic examples to train models and test software. A CSV of 189 USGS events yielded 1,792 distinct training pairs.">
</picture>

**[Download 1,792 examples (ZIP)](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/usgs-pairs.zip)** · [Get the desktop app](https://github.com/Longfordjames/Universal-messy-data-engine/actions/runs/53115806952#artifacts) (GitHub sign-in required)

Messy Data Generator turns your real CSV files and JSON documents into practice data for models and apps. It makes copies with mistakes and keeps the originals as an answer key.

<picture>
  <source media="(max-width: 650px)" srcset="docs/media/order-example-mobile.png">
  <img src="docs/media/order-example.png" width="100%" alt="Order 00103 calls for 8 espresso tampers to ship on 2026-06-12. In the copy, the quantity is 2026-06-12 and the ship date is 8.">
</picture>

[Try the 10 sample orders (ZIP)](https://github.com/Longfordjames/Universal-messy-data-engine/raw/refs/heads/main/docs/media/orders.zip)

Use the pairs to train a model to fix mistakes like this one. You can also test how your app handles a bad order or an error from another service before a customer gets stuck.

<picture>
  <source media="(max-width: 650px)" srcset="docs/media/results-mobile.png">
  <img src="docs/media/results.png" width="100%" alt="Ten runs on 189 earthquake records from the U.S. Geological Survey produced 1,792 distinct labeled pairs after removing 98 repeats. Values switched places in 656 pairs, went missing in 587 and gained extra spaces in 549. The desktop app passed the same 60 out of 60 tests on Windows, macOS and Linux.">
</picture>

[Read the guide](docs/guide.md) · [Repeat the earthquake example](docs/guide.md#reproduce-the-usgs-results) · [See the desktop test results](https://github.com/Longfordjames/Universal-messy-data-engine/actions/runs/53115806952)
