## 🎡 TASKS FOR ALL MY BOTS (ALUBOT IREBOT LALABOT DOTA2BOT SHARED)

- [ ] Better logging
- [ ] Double check if we can improve Exception handling (look in D:\CODe\Yoink)
- [ ] Docs: dev-docs folder maybe with some GitHub pages that explain how everything works (for 4 bots and shared utils)
- [ ] Docs: rst-docs with user facing docs (for 4 bots and shared utils)
- [ ] Review everything and file by file
- [ ] Docstrings: for shared package definitely full fledged numpy-style with all the sections: parameters / raises / returns / yields / maybe examples. For bots - idk, probably don't go as hard, maybe in utils it's worth to be detailed.
- [ ] Emoji double check
- [ ] Maybe write Claude.md ? Would it be useful ? what about .claude settings
- [ ] Is DevContainer worth it?
- [ ] A little bit less load on git-actions - I'm afraid my free accounts can hit limits if we keep adding actions - maybe reduce frequency
- [ ] Move the remaining queries and API `TypedDict`s to `shared.models` (`@db_row`/`@api_model`, `fetch_as` & co.) as files get touched: IreBot ~80 queries, AluBot 29, Dota2Bot 23, and `shared/typings`. Then delete `PoolTypedWithAny`.
- [ ] `sqlcheck`: compare each query's columns with its `@db_row` class, so a row that drifts from its query fails CI instead of prod.
