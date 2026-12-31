class StorageError(Exception):
    def __init__(self, code):
        super().__init__("Database operation failed")
        self.code = code


class EmailAlreadyRegistered(Exception):
    pass


class FoodPatternConflict(Exception):
    pass
