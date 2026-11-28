from fastapi import FastAPI

app = FastAPI(title="BeanLog API", version="0.1.0")

@app.get("/health")
def health():
    return {"status": "ok", "service": "beanlog"}

@app.get("/api/v1")
def welcome():
    return {"message": "Welcome to BeanLog!"}
