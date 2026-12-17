from hypothesis import settings

# No example database and no deadline: results depend only on the code and the seed.
settings.register_profile("factory", database=None, deadline=None, max_examples=200)
settings.load_profile("factory")
